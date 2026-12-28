"""Create the Captainship Report Gmail drafts.

Runs AFTER the churn runs (captainship_churn + owners_metrics_churn) have
filled the sheets — this module only reads the filled tabs, renders the
churn images, assembles each draft, and creates it in Gmail.

  python -m automations.captainship_drafts.run --only wayne --dry-run
  python -m automations.captainship_drafts.run --dry-run     # all 12, no send
  python -m ...run --dry-run --block wayne                   # one captainship only
  python -m automations.captainship_drafts.run --only wayne  # live: create draft
  python -m ...run --only wayne --send                       # live: SEND it
  python -m ...run --only wayne --dry-run --skip-sheets      # churn-only preview

BLOCKS (Eve, 2026-08-26). The drafts build in BLOCK order — Fiber 1 (Rafael),
Fiber 2 (Wayne, Starr), Fiber 3 (Tony, Chan, Sahil), B2B, NDS — and each block
is reviewed and sent on its own: review_gate posts one link per block inside the
day's 'Captainship Reports' thread, and each link's own checkmark mails only
that block. Nobody waits for the last draft to be assembled before the first
tanda can go out. config.BLOCKS is the single place that order lives.

!! DO NOT OPEN THESE DRAFTS IN GMAIL TO SEND THEM. !!
Proven 2026-07-27, after Eve got a whole batch of mangled reports: opening an
API-created draft in the Gmail compose window makes Gmail pull the inline
images out of the message into its own attachment store. What then goes out
has NO image parts at all — the recipient gets the body text, broken icons and
nothing attached. Gmail also reorders the parts on the way, which is what made
the first batch look "shuffled and mixed up". The same message sent through the
API arrives perfect, so `--send` is the supported way to deliver these:
review the .html preview in output/, then send with --send. Recipients live in
config.py (Captain.to), NOT in Gmail's To box.

--dry-run writes each assembled email to output/ as a .eml you can open
in any mail client to preview (images embedded) — nothing touches Gmail.
A LIVE run is idempotent: it deletes this captain's existing draft for the
same date before creating the new one, so re-running replaces rather than
piles up 12 more drafts. --no-replace opts out.
--skip-sheets skips the Sales Board screenshots (no browser login / no sheet
row-group toggling) — those sections show a 'pending' note.

Sections wired: Product Summary + Captainship Units (Sales Board shots), the
churn blocks, the fiber Activations PNG, and — since 2026-07-29 — the six
one-column-per-day metric boxes on the fiber drafts (cancel rate 0-30 / 30-60,
ABP %, activation 0-30 / 30-60, 6+ days out). Those read the tabs the daily
cancel-rate / activation-rate / ABP runs fill, so this must run AFTER them;
a box with no data for today shows a per-section 'pending' note.

Rafael / B2B / NDS still take their §2 from Tableau (Cancel Rates / Team Stats
Breakout). Fiber no longer does, so a fiber-only run needs no Tableau session
at all.

Since 2026-08-23 the rafael + fiber drafts also carry the per-owner knock
boards (knock_dispo_images.py): DAILY combined knocks boards every day, and
the Weekly Knock Dispositions boards (the wkd Sunday board, once per owner)
on Sun/Mon only — config.SECTION_DAYS gates the weekly section, and on its
off days it vanishes from the draft entirely (no heading, no intro bullet).
Those captures need a warm ownerville session, so a full build runs where the
Sunday board does (Lucy 1); elsewhere the sections degrade to per-owner
'pending' notes and the rest still builds.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import tempfile
from pathlib import Path
from typing import Optional

from automations.captainship_drafts import (
    config, churn_images, box_images, distro, email_build, fiber_png, preview,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_OUTPUT_DIR = _REPO_ROOT / "output"


def _sales_board_shots(captain, today, render_dir, *, logfn, errors=None):
    """(product_summary, units) from the Sales Board — degrades to (None, [])
    if every path fails, so the rest of the draft still builds (that section
    shows a 'pending' note carrying the LAST path's reason, recorded into
    `errors`).

    LOGIN-FREE FIRST (Eve, 2026-07-30). sheet_render reads the same cells and
    their formatting through the API token and screenshots a local HTML copy, so
    nothing here needs a Chrome profile signed into Google. That profile is the
    reason this report lived on Eve's laptop: the session expires every few weeks
    and the re-login needs 2FA physically at the machine that runs the report,
    and nobody sits at the mini. Replaying an exported session there was tried
    and is a dead end — it cost the source machine its session too (see
    sheet_shot.seed_cookies).

    The old screenshot path stays as the fallback, not out of nostalgia: on a
    machine that IS signed in it is the ground truth this render was verified
    against, so a break in the renderer degrades to the real screenshot instead
    of to a 'pending' note."""
    from automations.captainship_drafts import sheet_render
    _render_err = ""
    try:
        shots = sheet_render.captain_shots(captain.key, captain.flavor,
                                          render_dir, today=today)
        return shots.get("product_summary"), shots.get("units") or []
    except Exception as e:
        _render_err = f"{type(e).__name__}: {e}"
        logfn(f"  ⚠ login-free Sales Board render failed for {captain.key} "
              f"({_render_err}) — trying the screenshot path")
    try:
        from automations.captainship_drafts import sheet_shot
        shots = sheet_shot.captain_shots(captain.key, captain.flavor,
                                         render_dir, today=today)
        return shots.get("product_summary"), shots.get("units") or []
    except Exception as e:
        logfn(f"  ⚠ Sales Board screenshots skipped for {captain.key}: {e}")
        # Both paths are down: name the render's reason in the email itself.
        # The screenshot fallback's own error is the less useful of the two —
        # on an unattended machine it is always "not signed into Google", which
        # is expected there and tells nobody anything.
        if errors is not None:
            errors["product_summary"] = f"{_render_err or e}"
        return None, []


def _tableau_shots(captain, today, render_dir, *, logfn, errors=None):
    """(cancel_tableau, teamstats_tableau) for one captain — only the one its
    flavor uses is populated; the other stays None. Degrades to None on any
    failure OR an unconfigured source, so that §2 section shows a 'pending' note
    and the rest of the draft still builds (a failed pull must never post a
    wrong-looking image)."""
    try:
        from automations.captainship_drafts import sheet_render, tableau_shot
        # §1's renderer holds a LIVE sync-playwright in this thread, and a
        # second sync_playwright().start() in the same thread dies with "you are
        # using Playwright Sync API inside the asyncio loop". §1 runs first, so
        # from the moment the shared browser landed EVERY §2 Tableau shot in a
        # full build failed — all six B2B/NDS captains lost their Team Stats
        # Breakout while a single-captain `-m ...tableau_shot carlos` worked
        # fine, which is what made it look like a flaky Tableau session.
        # Closing here costs one browser relaunch for the next captain's §1.
        sheet_render.close_renderer()
        path = tableau_shot.captain_tableau_shot(
            captain.key, captain.flavor, render_dir, today=today, logfn=logfn)
    except Exception as e:
        logfn(f"  ⚠ Tableau §2 shot skipped for {captain.key}: {e}")
        if errors is not None:
            key = ("cancel_tableau" if captain.flavor in ("rafael", "fiber")
                   else "teamstats_tableau")
            errors[key] = f"{type(e).__name__}: {e}"
        path = None
    if captain.flavor in ("rafael", "fiber"):
        return path, None      # (cancel_tableau, teamstats_tableau)
    return None, path


def _norm_subject(s: str) -> str:
    """Normalize a subject for idempotency matching: drop parentheses and
    collapse whitespace. This is what lets the sweep still recognize drafts
    written under the OLD "(7/26)" subject format as the same day's draft —
    a format change must not orphan the drafts it was meant to replace."""
    return " ".join(s.replace("(", " ").replace(")", " ").split())


def _delete_prior_drafts(captain: config.Captain, today: dt.date,
                         *, logfn=print) -> int:
    """Delete this captain's already-existing draft(s) for `today` so a
    re-run REPLACES rather than accumulates. Matches on the normalized
    subject built by email_build.subject_for, so it can only ever hit this
    captain's draft for this date — never another captain's, never another
    day's, never a non-report mail (drafts only). Never fatal: a sweep that
    fails leaves a duplicate, which is far better than losing the run."""
    from automations.shared.gmail_draft import list_drafts, delete_draft
    want = _norm_subject(email_build.subject_for(captain, today))
    n = 0
    try:
        # Narrow the fetch to this report's drafts; the real check is `want`.
        for d in list_drafts(query='subject:"Captainship Report"'):
            if _norm_subject(d.get("subject") or "") != want:
                continue
            delete_draft(d["draft_id"], logfn=logfn)
            n += 1
    except Exception as e:
        logfn(f"  ⚠ prior-draft sweep failed for {captain.key} "
              f"({type(e).__name__}: {e}) — a duplicate may result")
    return n


def _preview_eml(captain: config.Captain, today: dt.date) -> Path:
    """Where --dry-run parks this captain's built email for review."""
    return _OUTPUT_DIR / f"captainship_draft_{captain.key}_{today:%Y%m%d}.eml"


def _apply_cc(msg, cc) -> None:
    """Put `cc` on the message (replacing any Cc it already has). No-op when
    empty, so the normal send is byte-identical to the reviewed file."""
    if not (cc or "").strip():
        return
    if msg["Cc"] is None:
        msg["Cc"] = cc
    else:
        msg.replace_header("Cc", cc)


def _apply_subject_prefix(msg, prefix) -> None:
    """Prepend `prefix` to the Subject — 'Sample' on a preview send, so the
    copy that lands next to the real morning report is identifiable in the
    inbox instead of reading as a duplicate (Eve 2026-08-27). Idempotent: a
    subject that already starts with it is left alone."""
    text = (prefix or "").strip()
    if not text:
        return
    subject = msg["Subject"] or ""
    if subject.startswith(text):
        return
    new = f"{text} {subject}".strip()
    if msg["Subject"] is None:
        msg["Subject"] = new
    else:
        msg.replace_header("Subject", new)


def _send_reviewed(selected, today: dt.date, *, to_override=None,
                   cc=None, subject_prefix=None,
                   allow_unreviewed: bool = False,
                   allow_incomplete: bool = False, logfn=print,
                   delivered: Optional[list] = None) -> int:
    """Send the .eml files --dry-run already wrote for `today`, untouched.

    This is the approval gate. It deliberately does NOT rebuild: re-reading the
    Sales Board could pick up a number that changed since Eve looked, and the
    whole point is that what lands in people's inboxes is byte-identical to
    what she approved. A captain with no preview on disk is skipped loudly
    rather than silently rebuilt.

    `delivered`, si se pasa, recibe las claves que REALMENTE salieron. El conteo
    de fallas (el valor de retorno, y el exit code) dice cuantos no salieron
    pero no cuales, y el hilo de Slack necesita los nombres: sin esto anotaba
    como enviados a los que fallaron y nadie los reintentaba nunca
    (2026-09-20, Rafael y Tony)."""
    from email import policy
    from email.parser import BytesParser
    from automations.captainship_drafts.mailer import Mailer

    failures = 0
    # GUARD 1 — are these the files that were reviewed? The PDF the approvers
    # tick lives in Drive (shared); the .eml this mails live in output/ (per
    # machine). On 2026-07-31 those diverged: the mini built and posted, Eve's
    # box rebuilt the drafts after a fix and refreshed the Drive PDF in place,
    # so the approved PDF showed corrected reports while the mini still held
    # the broken .eml — and the mini is what sent. Twelve captainships went out
    # with a blank Product Summary that nobody had approved. Refusing here is
    # the only place that can catch it, because it is the only place that sees
    # both the local files and the reviewed stamp.
    #
    # PER BLOCK since 2026-08-26: the reviewed artefact is no longer one PDF of
    # twelve, it is one PDF per block (config.BLOCKS), each with its own link,
    # its own checkmark and its own fingerprint in Drive. So the comparison is
    # per block too — a fiber-2 rebuild must not invalidate the nds approval
    # that was given an hour earlier off a PDF nothing touched.
    #
    # A PARTIAL SEND STILL GETS THE FULL CHECK. When only some of a block's
    # captains are going out — the partial-send path, or a hand-run `--only
    # wayne` — the fingerprint compared is still the BLOCK's whole .eml set, not
    # just the ones being mailed. Weakening it to the selected files would mean
    # the held captain's draft could be rebuilt underneath an approval and
    # nothing would notice; upstream held the same line for a partial day
    # against the whole day's set, and the block is now what that day was.
    if not allow_unreviewed:
        picked = {c.key for c in selected}
        for blk in config.BLOCKS:
            members = set(blk.captains)
            if not (members & picked):
                continue
            try:
                from automations.captainship_drafts import review_gate
                want = review_gate.reviewed_digest(today, blk)
                have = review_gate.eml_digest(today, blk)
            except Exception as e:  # noqa: BLE001 — a check that cannot run
                want = have = None  # must not become a reason not to send
                logfn(f"  ⚠ {blk.key}: could not verify the previews against "
                      f"the reviewed PDF ({type(e).__name__}: {e}) — sending "
                      f"unverified")
            if want and have and want != have:
                logfn(f"  ✗ REFUSING TO SEND {blk.key} ({blk.who}): these "
                      f"previews are not the ones that were reviewed (reviewed "
                      f"{want}, on this machine {have}).\n"
                      f"    The PDF the approvers ticked was built from a "
                      f"DIFFERENT set of .eml files — most likely on the other "
                      f"machine.\n"
                      f"    Rebuild here (`run.py --dry-run --block "
                      f"{blk.key}`), re-run `review_gate.py --refresh --block "
                      f"{blk.key}`, and get a fresh checkmark. "
                      f"--allow-unreviewed overrides this.")
                # Drop the whole block from this send; the others still go.
                # Only what was actually going out counts as a failure — a
                # partial send that loses its block did not fail the captains
                # it was never mailing.
                failures += len(members & picked)
                selected = [c for c in selected if c.key not in members]
                continue
            if want and have:
                logfn(f"  ✓ {blk.key}: previews match the reviewed PDF ({have})")
            elif not want:
                logfn(f"  ⚠ {blk.key}: the reviewed PDF carries no fingerprint "
                      f"(built before this check existed) — sending unverified")

    # GUARD 3 — nobody who joined the captainship TODAY is left out (Eve
    # 2026-12-01: "ese mail se tiene que rearmar con esa persona, sino no se
    # envia sin ella ese dia"; Rafael's went out at 08:06 CT without Vincent
    # Dodson, whose ✅ line had gone up at 07:42). Refuses a captain whose ✅
    # line from today is still unticked, or whose draft is older than a row
    # added today. The auto-check (review_gate.newcomer_check) is what applies
    # the ✅, tops the numbers off and rebuilds; this is the last lock, so a
    # human ✅ or a hand-run --send-reviewed can't slip past it either.
    # Sample sends (--to) are exempt. Fails OPEN on a read error.
    if not to_override:
        try:
            from automations.new_owners import bank, captain_gate as _G
            _entries = bank.log_entries(bank.open_log(
                bank.open_by_key(bank.SHEET_ID), logfn=lambda *_: None))
        except Exception as e:  # noqa: BLE001
            _entries = None
            logfn(f"  ⚠ could not read who joined a captainship today "
                  f"({type(e).__name__}: {str(e)[:80]}) — not checked")
        if _entries is not None:
            keep = []
            for captain in selected:
                j = _G.joins_today(captain.key, today, entries=_entries)
                eml = _preview_eml(captain, today)
                built = eml.stat().st_mtime if eml.exists() else None
                late = [n for n, at in j["added"]
                        if at is not None and built is not None
                        and built < at.timestamp()]
                if j["pending"] or late:
                    failures += 1
                    who = ", ".join(j["pending"] or late)
                    logfn(f"  ✗ REFUSING TO SEND {captain.key}: {who} joined "
                          f"this captainship today and "
                          + ("the ✅ is still missing" if j["pending"] else
                             "this draft was built before they were added")
                          + " — the auto-check rebuilds it with them and "
                            "sends it.")
                    continue
                keep.append(captain)
            selected = keep

    # One SMTP login for the whole set (see mailer.py for why SMTP and not the
    # Gmail API). Opened lazily, so a run where every preview is missing never
    # touches the network.
    with Mailer(logfn=logfn) as mailer:
        for captain in selected:
            eml = _preview_eml(captain, today)
            if not eml.exists():
                failures += 1
                logfn(f"  ✗ {captain.key}: no preview for {today} at {eml.name} "
                      f"— run with --dry-run first, then review it")
                continue
            recipient = to_override or captain.recipients(logfn=logfn)
            if not recipient.strip():
                failures += 1
                logfn(f"  ✗ {captain.key}: no recipient — the "
                      f"{distro.group_name(captain.key)!r} contact group is "
                      f"empty/missing AND RECIPIENTS[{captain.key!r}] is blank "
                      f"— skipped")
                continue
            msg = BytesParser(policy=policy.default).parsebytes(eml.read_bytes())
            # GUARD 2 — never mail a report that still says a section could not
            # be captured. Independent of guard 1 on purpose: that one proves
            # the files match what was reviewed, this one proves the files are
            # worth sending at all. A report whose Product Summary is an empty
            # yellow box is not a report, whoever ticked it.
            if not allow_incomplete:
                body = msg.get_body(preferencelist=("html",))
                html = body.get_content() if body is not None else ""
                if email_build.PENDING_MARK in html:
                    failures += 1
                    n = html.count(email_build.PENDING_MARK)
                    # NOMBRAR la seccion, no solo contarla. El contador solo
                    # decia "1 section(s)", y sin el nombre no hay forma de
                    # saber que arreglar: logtail no llega al .eml (solo lee
                    # output/logs) y el log del armado no imprime la nota.
                    # El renderer escribe "— <seccion> <PENDING_MARK>", asi
                    # que el nombre esta ahi al lado (Eve, 2026-09-03: una
                    # tarde entera para identificar UNA seccion de Pat).
                    import re as _re
                    which = _re.findall(
                        r"—\s*([^<>—]{1,80}?)\s*"
                        + _re.escape(email_build.PENDING_MARK), html)
                    named = (": " + ", ".join(dict.fromkeys(w.strip()
                                                            for w in which))
                             if which else "")
                    logfn(f"  ✗ {captain.key}: NOT SENT — {n} section(s) still "
                          f"read '{email_build.PENDING_MARK}'{named}. Fix the "
                          f"source and rebuild, or --allow-incomplete to send "
                          f"anyway.")
                    continue
            if msg["To"] is None:
                msg["To"] = recipient
            else:
                msg.replace_header("To", recipient)
            # Headers only — the BODY is still the byte-identical reviewed
            # message. Both of these exist for the same job --to does: showing
            # a real report to a few people before it goes to the list.
            # smtplib.send_message reads Cc off the header, so a copy needs no
            # separate envelope handling.
            _apply_cc(msg, cc)
            _apply_subject_prefix(msg, subject_prefix)
            n_to = len([a for a in recipient.split(",") if a.strip()])
            logfn(f"  sending {captain.key}: {msg['Subject']!r} -> {n_to} "
                  f"recipient(s)")
            try:
                mailer.send(msg)
                logfn(f"  ✓ {captain.key}: sent")
                if delivered is not None:
                    delivered.append(captain.key)
            except Exception as e:
                failures += 1
                logfn(f"  ✗ {captain.key}: send failed: {type(e).__name__}: {e}")
    return failures


def _capture_one(captain: config.Captain, today: dt.date, render_dir: Path,
                 *, skip_sheets: bool = False, skip_tableau: bool = False,
                 fresh_knocks: bool = False, drop_owners=None, logfn=print):
    """Capture all of a captain's section images into a bundle, or None if the
    captain yielded no images. Email assembly happens later (in main), AFTER
    cross-captain size normalization, so same-flavor sections share one size."""
    logfn(f"\n--- {captain.key} ({captain.display_name}, {captain.flavor}) ---")
    # bundle key -> why that capture failed. email_build prints it under the
    # section's 'pending' note, so a blank section in a report Eve is reading
    # says what broke instead of sending her back to a log on another machine.
    errors: dict = {}
    churn = churn_images.render_captain(captain, today, render_dir, logfn=logfn)
    # The daily metric boxes (cancel / activation / ABP / 6-days). Never fatal:
    # a box that can't be read is left out of the bundle and its section says
    # so, rather than taking the whole draft down.
    try:
        boxes = box_images.render_captain(captain, today, render_dir, logfn=logfn)
    except Exception as e:  # noqa: BLE001
        logfn(f"  ⚠ metric boxes skipped for {captain.key}: "
              f"{type(e).__name__}: {e}")
        errors["boxes"] = f"{type(e).__name__}: {e}"
        boxes = {}
    churn_wireless = [c for c in churn if c[0].lower().startswith("wireless")]
    churn_ni = [c for c in churn if not c[0].lower().startswith("wireless")]

    # The sections that actually run TODAY — config.SECTION_DAYS gates (the
    # Sun/Mon-only weekly knock boards) resolve here ONCE, and email_build
    # resolves through the same sections_on, so capture and email can't
    # disagree about what today's draft carries.
    kinds_today = {k for _, k in captain.sections_on(today)}

    # Per-owner knock boards (Raf's Loom + Slack asks, 2026-08-23): the DAILY
    # combined knocks boards every day, plus the Weekly Knock Dispositions
    # boards on Sun/Mon. ONE capture call serves both — one roster lookup,
    # one ownerville session (see knock_dispo_images.capture_sections).
    # Captured ONLY for flavors whose SECTION_KINDS declare the kinds —
    # scoping another flavor in or out is a config.py edit; nothing here
    # changes. Never fatal: capture_sections isolates per owner, and a
    # roster/session-level crash degrades to the sections' pending notes.
    knock_dispo: list = []
    daily_knocks: list = []
    if kinds_today & {"knock_dispo", "daily_knocks"}:
        try:
            from automations.captainship_drafts import knock_dispo_images
            kd = knock_dispo_images.capture_sections(
                captain, today, render_dir,
                want_daily="daily_knocks" in kinds_today,
                want_weekly="knock_dispo" in kinds_today,
                reuse=not fresh_knocks, drop_owners=drop_owners,
                logfn=logfn, errors=errors)
            daily_knocks = kd["daily_knocks"]
            knock_dispo = kd["knock_dispo"]
        except Exception as e:  # noqa: BLE001
            logfn(f"  ⚠ knock boards skipped for {captain.key}: "
                  f"{type(e).__name__}: {e}")
            for _k in ("daily_knocks", "knock_dispo"):
                if _k in kinds_today:
                    errors[_k] = f"{type(e).__name__}: {e}"

    if skip_sheets:
        logfn("  (‑‑skip-sheets) Sales Board screenshots skipped")
        ps, units = None, []
        errors["product_summary"] = "skipped by --skip-sheets"
    else:
        ps, units = _sales_board_shots(captain, today, render_dir, logfn=logfn,
                                       errors=errors)

    # Only pull a Tableau shot if a section actually renders one. Since
    # 2026-07-29 the fiber drafts read their cancel rates off the sheet boxes
    # instead, so fiber no longer has a cancel_tableau section — capturing it
    # anyway would spend a Tableau session per captain on an image nothing
    # shows.
    wants_tableau = bool(kinds_today & {"cancel_tableau",
                                        "teamstats_tableau"})
    if skip_tableau or not wants_tableau:
        if skip_tableau:
            logfn("  (‑‑skip-tableau) Tableau §2 shot skipped")
            errors["cancel_tableau"] = "skipped by --skip-tableau"
            errors["teamstats_tableau"] = "skipped by --skip-tableau"
        cancel_tableau, teamstats_tableau = None, None
    else:
        cancel_tableau, teamstats_tableau = _tableau_shots(
            captain, today, render_dir, logfn=logfn, errors=errors)

    # Penetration Report (Raf's Loom 11/26): Tableau Market Expectations for
    # the captain's owners, captain left out. Never fatal — a failure is the
    # section's pending note, never a wrong picture.
    penetration = None
    if "penetration" in kinds_today and not skip_tableau:
        try:
            from automations.captainship_drafts import (penetration_shot,
                                                        sheet_render)
            # Same trap as _tableau_shots: §1's renderer holds a live sync
            # playwright in this thread; a second one dies with "Sync API
            # inside the asyncio loop".
            sheet_render.close_renderer()
            penetration = penetration_shot.captain_penetration_shot(
                captain.key, today, render_dir, logfn=logfn)
        except Exception as e:  # noqa: BLE001
            logfn(f"  ⚠ penetration shot failed for {captain.key}: "
                  f"{type(e).__name__}: {e}")
            errors["penetration"] = f"{type(e).__name__}: {e}"
    elif "penetration" in kinds_today:
        errors["penetration"] = "skipped by --skip-tableau"

    # 2nd rounds each owner did, ranked (Raf 12/27). Never fatal, same as above.
    second_rounds = None
    if "owner_second_rounds" in kinds_today:
        try:
            from automations.captainship_drafts import (owner_second_rounds,
                                                        sheet_render)
            from automations.captainship_drafts.email_build import NO_DATA_MARK
            sheet_render.close_renderer()       # same playwright trap as above
            second_rounds = owner_second_rounds.captain_png(
                captain, today, render_dir, logfn=logfn)
            if second_rounds is None:
                errors["owner_second_rounds"] = (
                    f"{NO_DATA_MARK} none of these offices are open to us in OwnerVille")
        except Exception as e:  # noqa: BLE001
            logfn(f"  ⚠ 2nd rounds failed for {captain.key}: "
                  f"{type(e).__name__}: {e}")
            errors["owner_second_rounds"] = f"{type(e).__name__}: {e}"

    bundle = {
        "product_summary": ps,
        "units": units,
        "churn_ni": churn_ni,
        "churn_wireless": churn_wireless,
        # §2 Tableau shots (cancel rates / team stats breakout), filtered to the
        # captain's team. None → email_build shows a per-section 'pending' note.
        "cancel_tableau": cancel_tableau,
        "teamstats_tableau": teamstats_tableau,
        "penetration": penetration,
        "owner_second_rounds": second_rounds,
        "boxes": boxes,
        # (owner, png|None) per captainship owner — same (title, path) list
        # shape the churn/units keys ride, so the bundle plumbing (and
        # _normalize_sizes' per-index handling, if ever wanted) fits as-is.
        # daily_knocks is the daily twin (summary first, then the owners).
        "knock_dispo": knock_dispo,
        "daily_knocks": daily_knocks,
        "fiber_activation": (fiber_png.fiber_activation_png(
            captain.key, today, render_dir, logfn=logfn)
            if captain.flavor == "fiber" else None),
        # Why anything above is missing (see _pending in email_build).
        "errors": errors,
    }
    # Last week's dispositions as an attached PDF, EVERY day (Rafael
    # 2026-08-27: he compares last week against the day prior). Reads the
    # PNGs Sunday's run already wrote — no pull, no session, and None when
    # there are none, so it can only ever add to a report, never hold one up.
    if "knock_dispo" in {k for _h, k in captain.sections}:
        from automations.captainship_drafts import weekly_pdf
        bundle["weekly_pdf"] = weekly_pdf.build(captain, today, render_dir,
                                                logfn=logfn)
    # And YESTERDAY's boards as PDFs too — one for the whole captainship, one
    # per owner (Rafael via Eve, 2026-09-01, so a captain can forward an office
    # its own page). Printed from the same PNGs the body embeds: no pull, no
    # session, and an empty list when there are none.
    if "daily_knocks" in {k for _h, k in captain.sections}:
        from automations.captainship_drafts import daily_pdf
        from automations.captainship_drafts import knock_dispo_images as _kdi
        bundle["daily_pdfs"] = daily_pdf.build(
            captain, today, daily_knocks,
            day=_kdi.daily_target(today), logfn=logfn)
    # A box that rendered into nothing is a per-slot miss, not a whole-tab
    # failure — say which slot rather than leaving that one section mute.
    for _h, _k in captain.sections_on(today):
        if _k.startswith("box:") and _k.split(":", 1)[1] not in boxes:
            errors.setdefault(_k, "no box rendered for this slot on this run")
    n_imgs = sum([ps is not None, len(units), len(churn), len(boxes),
                  len([1 for _o, _p in knock_dispo if _p]),
                  len([1 for _o, _p in daily_knocks if _p]),
                  cancel_tableau is not None, teamstats_tableau is not None,
                  bundle["fiber_activation"] is not None,
                  penetration is not None,
                  second_rounds is not None])
    if not n_imgs:
        logfn(f"  ⚠ no images at all for {captain.key} — skipping")
        return None
    bundle["_n_imgs"] = n_imgs
    return bundle


def _pad_pngs_to_common_width(paths) -> None:
    """Right-pad every PNG in `paths` with white to the group's MAX width, in
    place, so same-flavor same-section shots share one width. Height is left
    alone — it legitimately varies with row count. No-op for <2 images or when
    all are already equal width."""
    from PIL import Image
    ps = [Path(p) for p in paths if p]
    if len(ps) < 2:
        return
    ims = [(p, Image.open(p).convert("RGB")) for p in ps]
    target = max(im.width for _, im in ims)
    for p, im in ims:
        if im.width == target:
            continue
        canvas = Image.new("RGB", (target, im.height), "white")
        canvas.paste(im, (0, 0))          # content left-aligned, white on right
        canvas.save(p)


def _normalize_sizes(built, *, logfn=print) -> None:
    """Pad each SHEET-SCREENSHOT section's PNGs to a common width WITHIN each
    flavor, so every fiber Product Summary is one width, etc. Those vary in
    pixel width because sheet column widths differ per captain.

    Matching only reaches as far as ONE RUN, which since the block split
    (2026-08-26) can be a single block. The 4am build still does all 13 in one
    process, so the normal day is unchanged; a block rebuilt on its own matches
    within itself. Widening it would mean keeping every captain's PNGs around
    between runs to pad against, and a few pixels of right-hand white is not
    worth a cross-run cache.

    The churn images and metric boxes are deliberately left out — see the note
    below. Runs across all captains of a flavor present in THIS run (a
    single-captain run has nothing to match)."""
    from collections import defaultdict
    by_flavor: dict = defaultdict(list)
    for captain, bundle in built:
        by_flavor[captain.flavor].append(bundle)
    for flavor, bundles in by_flavor.items():
        for key in ("product_summary", "cancel_tableau", "teamstats_tableau",
                    "fiber_activation"):
            _pad_pngs_to_common_width([b.get(key) for b in bundles])
        # NOT normalized: the churn images and the metric boxes. Both are OUR
        # renders, and since 2026-07-29 their width is meaningful — it's the
        # number of days that tab actually holds. Padding a 2-day box out to a
        # 7-day one's width would put back exactly the empty strip on the right
        # that Eve asked us to remove. Only the sheet SCREENSHOTS get matched,
        # which is what this step was built for (per-captain column widths).
        # The per-owner knock boards (knock_dispo AND daily_knocks) stay out
        # for the same reason: their width is the office's live
        # disposition-column count.
        #
        # (caption, path) lists — normalize per index so fiber's New-Internet and
        # All-Units unit charts each match their counterpart across captains.
        for key in ("units",):
            depth = max((len(b.get(key) or []) for b in bundles), default=0)
            for i in range(depth):
                _pad_pngs_to_common_width(
                    [b[key][i][1] for b in bundles if len(b.get(key) or []) > i])


def record_build(selected, failed_names, *, dry_run: bool) -> bool:
    """Leave today's manifest for a FULL build, so the review gate can tell a
    clean re-run from a failed morning.

    2026-12-23: the 4am build failed, the re-run finished clean, and the gate
    still held all sixteen captains ("captainship_drafts failed or left no
    trace"): day_state keeps saying FAILED after a `lucy rerun`, and only a
    manifest clears it (scope.held_captains). Names in `failed` hold just those
    captains.

    A build of SOME captains (--only / --block) writes nothing: it says nothing
    about the others. alert=False: the orchestrator already alerts on exit 1."""
    if not dry_run:
        return False
    if {c.key for c in config.CAPTAINS} - {c.key for c in selected}:
        return False
    try:
        from automations.shared import run_manifest
        run_manifest.write_manifest("captainship_drafts", failed=failed_names,
                                    kind="captain", alert=False)
        return True
    except Exception as e:  # noqa: BLE001 - bookkeeping never fails the build
        print(f"  ⚠ build manifest not written ({type(e).__name__}: {e})")
        return False


def main(argv=None) -> int:
    # Flush every line as it is printed. Under the orchestrator stdout is a pipe,
    # so Python block-buffers it and a run killed by its timeout takes the whole
    # log with it — the first unattended run on the mini hit the 45-minute cap
    # and left 12 lines of venv warnings and no clue where it had got to.
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:       # noqa: BLE001 — diagnostics must never break a run
        pass
    ap = argparse.ArgumentParser(prog="captainship_drafts")
    ap.add_argument("--date", default=None,
                    help="Override today's date (YYYY-MM-DD).")
    ap.add_argument("--only", default=None,
                    help="Comma-separated captain keys "
                         f"({', '.join(c.key for c in config.CAPTAINS)}). "
                         "Default: all 12.")
    ap.add_argument("--block", default=None,
                    help="Comma-separated BLOCK keys "
                         f"({', '.join(b.key for b in config.BLOCKS)}) — the "
                         "unit a review link and a checkmark cover. Combines "
                         "with --only (intersection). Default: every block, "
                         "built in block order.")
    ap.add_argument("--dry-run", action="store_true",
                    help="Write each draft to output/*.eml for preview; "
                         "do NOT create the Gmail draft.")
    ap.add_argument("--skip-sheets", action="store_true",
                    help="Skip Sales Board screenshots (no browser/sheet "
                         "writes); those sections show a 'pending' note.")
    ap.add_argument("--no-wait", action="store_true",
                    help="Build right away even if a metric/churn tab this "
                         "reads is not filled for today yet (see "
                         "readiness.py). Default: wait for it, up to "
                         "readiness.DEADLINE.")
    ap.add_argument("--fresh-knocks", action="store_true",
                    help="Re-pull the knock boards instead of reusing today's "
                         "capture. The reuse manifest keys on the DATE, so a "
                         "rebuild after a board's layout changed would ship "
                         "the morning's PNGs unchanged — this is the switch "
                         "that makes a same-day rebuild show the new board.")
    ap.add_argument("--skip-tableau", action="store_true",
                    help="Skip the §2 Tableau shots (no Tableau session); those "
                         "sections show a 'pending' note.")
    ap.add_argument("--no-replace", action="store_true",
                    help="Keep any existing draft for the same captain+date "
                         "instead of deleting it first (default: replace).")
    ap.add_argument("--send", action="store_true",
                    help="SEND each report to the captain's configured "
                         "recipient instead of leaving a draft. Use this "
                         "rather than opening the draft in Gmail — opening it "
                         "strips the inline images out of the sent mail.")
    ap.add_argument("--send-reviewed", action="store_true",
                    help="Send the previews already sitting in output/ for "
                         "this date — the EXACT files you reviewed. Builds "
                         "nothing, re-reads no sheet, so what goes out cannot "
                         "differ from what you approved. This is the approval "
                         "gate: --dry-run first, look, then this.")
    ap.add_argument("--allow-unreviewed", action="store_true",
                    help="With --send-reviewed: mail even when these "
                         "previews are not the ones the approved PDF "
                         "was built from. Only when you know why they "
                         "differ.")
    ap.add_argument("--drop-owner", action="append", default=None,
                    metavar="NAME",
                    help="Leave this owner OUT of the knock sections on "
                         "purpose (repeatable, or comma-separated). Same "
                         "treatment an office we have no access to gets: grey "
                         "note, no sub-heading, still counted in the summary's "
                         "'(N of M ICDs)'. Use it when a board is KNOWN broken "
                         "and the fix is elsewhere — it is the honest way past "
                         "the send guard, unlike --allow-incomplete, which "
                         "mails the yellow hole.")
    ap.add_argument("--allow-incomplete", action="store_true",
                    help="With --send-reviewed: mail reports that still "
                         "show a 'could not be captured' note. Off by "
                         "default — a blank section is not a report.")
    ap.add_argument("--sent-keys-out", default=None, metavar="PATH",
                    help="With --send-reviewed: write the keys that ACTUALLY "
                         "went out, one per line, to PATH. review_gate uses it "
                         "to lock the thread on the delivered ones only — the "
                         "exit code counts failures but cannot name them.")
    ap.add_argument("--to", default=None, metavar="ADDR",
                    help="With --send: send to ADDR instead of the captains' "
                         "real distribution lists. Use this to test a real "
                         "report on yourself before mailing 145 people.")
    ap.add_argument("--cc", default=None, metavar="ADDR",
                    help="Add a Cc (comma-separated) to this send. Headers "
                         "only — the reviewed body is untouched. For showing "
                         "a real report to a couple of people alongside "
                         "--to.")
    ap.add_argument("--subject-prefix", default=None, metavar="TEXT",
                    help="Prepend TEXT to the Subject of what goes out, e.g. "
                         "--subject-prefix Sample, so a preview copy is not "
                         "read as a duplicate of the morning's report.")
    ap.add_argument("--note", default=None, metavar="TEXT",
                    help="One line rendered in BOLD above the greeting, e.g. "
                         "--note \"Please consider this last update...\". For "
                         "the day a draft is rebuilt after its first version "
                         "already reached the captains, so they know which "
                         "copy to read. Off by default.")
    ap.add_argument("--distro-check", action="store_true",
                    help="Print where each captain's recipients come from "
                         "(their 'Captainship - <Name>' contact group vs the "
                         "fallback list in config.py) and exit. Builds "
                         "nothing, sends nothing.")
    ap.add_argument("--preview-kinds", action="store_true",
                    help="Also run sections still held in config.PREVIEW_KINDS "
                         "(e.g. b2b's weekly knock dispositions) — for the "
                         "one-captain preview before a rollout. Never on the "
                         "scheduled run.")
    args = ap.parse_args(argv)
    if args.preview_kinds:
        import os
        os.environ[config.PREVIEW_ENV] = "1"

    today = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    # Set before ANY message is built: email_build reads it while rendering.
    if args.note:
        email_build.NOTICE = args.note
    keys = ({k.strip() for k in args.only.split(",")} if args.only
            else {c.key for c in config.CAPTAINS})
    unknown = keys - set(config.BY_KEY)
    if unknown:
        print(f"Unknown captain key(s): {sorted(unknown)}. "
              f"Valid: {[c.key for c in config.CAPTAINS]}")
        return 1
    if args.block:
        bkeys = [b.strip() for b in args.block.split(",") if b.strip()]
        unknown_b = [b for b in bkeys if b not in config.BLOCK_BY_KEY]
        if unknown_b:
            print(f"Unknown block key(s): {unknown_b}. "
                  f"Valid: {[b.key for b in config.BLOCKS]}")
            return 1
        keys &= {k for b in bkeys for k in config.BLOCK_BY_KEY[b].captains}
        if not keys:
            print("--block and --only don't overlap — nothing selected.")
            return 1
    # BLOCK ORDER, not roster order (Eve 2026-08-26): Fiber 1 → Fiber 2 →
    # Fiber 3 → B2B → NDS. This is the order the drafts BUILD in, which is what
    # makes "approve a block while the rest are still assembling" work — the
    # first link can only go up early if the first block is what finishes first.
    selected = [c for c in config.captains_in_order() if c.key in keys]
    # Not live yet: only ever reached by naming them in --only.
    selected += [c for c in config.PREVIEW_CAPTAINS if c.key in keys]

    if args.distro_check:
        print("=== Captainship recipients — contact group vs config.py ===")
        drifted = distro.diff_report([c.key for c in selected])
        print(f"\n{drifted} captain(s) whose group differs from config.py."
              if drifted else "\nEvery group matches config.py.")
        return 0

    mode = ("SEND REVIEWED" if args.send_reviewed else
            "DRY-RUN (preview .eml)" if args.dry_run else
            "LIVE SEND" if args.send else "LIVE (create drafts)")
    print(f"=== Captainship Drafts — {today.isoformat()} ({mode}) ===")
    picked = {c.key for c in selected}
    for blk in config.BLOCKS:
        mine = [k for k in blk.captains if k in picked]
        if mine:
            print(f"  block {blk.key} ({blk.label}): {mine}")

    if args.send_reviewed:
        # Nothing to capture — this path only mails what's already on disk.
        went: list = []
        n = _send_reviewed(selected, today, to_override=args.to,
                           cc=args.cc, subject_prefix=args.subject_prefix,
                           allow_unreviewed=args.allow_unreviewed,
                           allow_incomplete=args.allow_incomplete,
                           delivered=went)
        if args.sent_keys_out:
            # Se escribe SIEMPRE, incluso vacio: el que llama distingue "no
            # salio ninguno" de "esta corrida no supo decirlo" por la
            # existencia del archivo, no por su contenido.
            try:
                Path(args.sent_keys_out).write_text("\n".join(went),
                                                    encoding="utf-8")
            except OSError as e:
                print(f"  ⚠ could not write --sent-keys-out: {e}")
        if n:
            print(f"\n✗ {n} captain(s) not sent.")
            # THE COUNT, not a flat 1. review_gate reads this exit code as the
            # number of captains that failed and puts it straight in the Slack
            # line; a flat 1 made a block where the digest guard refused
            # EVERYTHING announce itself as "1 failure(s)", which reads as
            # almost fine. It was zero delivered (2026-09-10).
            return n
        print("\n=== done ===")
        return 0

    # config.RENDER_DIR, not a local temp path: knocks_capture.py writes the
    # knock boards + their manifest here BEFORE this build runs, and the build
    # reuses them instead of re-opening a 2h ownerville session. Two modules
    # agreeing on a directory by copy-paste is how that quietly stops working.
    render_dir = config.RENDER_DIR
    failures = 0

    # Don't build on yesterday's numbers (Eve 2026-09-21): the fills this reads
    # run on Lucy 1 and the 06:45 clock fence can't see them finish, so look
    # at the tabs themselves and wait until they carry today. Instant on a
    # normal morning; see readiness.py for the deadline and the alert. A
    # backdated --date rebuild is checking history, not today — never wait.
    # BACKDATED, not "any --date" (2026-09-23): review_gate's 07:15 deadline
    # build passes --date <today>, and skipping the wait there put up all six
    # blocks with cancel / ABP / churn still on 9/22.
    if not (args.no_wait or args.skip_sheets or today != dt.date.today()):
        from automations.captainship_drafts import readiness
        readiness.wait_for_fills(selected, today,
                                 logfn=lambda m: print(m, flush=True))

    # Pass 1: capture every captain's images. Pass 2 (below) assembles + emits,
    # with a size-normalization step in between so same-flavor sections match.
    built = []
    failed_names: list = []
    for captain in selected:
        try:
            bundle = _capture_one(captain, today, render_dir,
                                  skip_sheets=args.skip_sheets,
                                  skip_tableau=args.skip_tableau,
                                  fresh_knocks=args.fresh_knocks,
                                  drop_owners=args.drop_owner)
        except Exception as e:
            failures += 1
            failed_names.append(captain.display_name)
            print(f"  ✗ {captain.key}: capture failed: {e}")
            continue
        if bundle is None:
            failures += 1
            failed_names.append(captain.display_name)
            continue
        built.append((captain, bundle))

    _normalize_sizes(built)

    # Assemble + emit per captain, ISOLATED: an assembly or Gmail failure on
    # one captain must not abort the other 11 (it did on 2026-07-25 — the run
    # stopped dead after the first draft and 11 captains got nothing).
    for captain, bundle in built:
        try:
            msg = email_build.build(captain, bundle, today)
            # Resolved only for a real send: expanding 12 contact groups on
            # every --dry-run build would be 12 People API calls for nothing.
            recipient = (args.to or captain.recipients()) if args.send else ""
            if args.send:
                msg.replace_header("To", recipient)
                _apply_cc(msg, args.cc)
                _apply_subject_prefix(msg, args.subject_prefix)
            # The SIZE, every build, because Gmail's 25MB is a cliff: a
            # message past it fails to send rather than arriving degraded, and
            # this number is the only warning before that happens (the boards
            # got PDF copies on 2026-09-01 — see email_build.MAX_ATTACH_BYTES).
            n_att = sum(1 for _p in msg.iter_attachments()
                        if _p.get_filename())
            print(f"  built draft: subj={msg['Subject']!r}, "
                  f"{bundle['_n_imgs']} image(s), {n_att} attachment(s), "
                  f"{len(bytes(msg)) / (1024 * 1024):.1f} MB")

            if args.send and not args.dry_run:
                if not recipient.strip():
                    failures += 1
                    failed_names.append(captain.display_name)
                    print(f"  ✗ {captain.key}: --send but no recipient — "
                          f"{distro.group_name(captain.key)!r} is empty/missing "
                          f"and the config.py fallback is blank — skipped")
                    continue
                # Always leave the reviewable .html next to the sent mail, so
                # there's a record of exactly what went out.
                _OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
                eml = _OUTPUT_DIR / (
                    f"captainship_sent_{captain.key}_{today:%Y%m%d}.eml")
                eml.write_bytes(bytes(msg))
                preview.eml_to_html(eml)
                from automations.captainship_drafts.mailer import send_one
                # Sweep any leftover draft for this captain+date first, so a
                # sent report doesn't leave a stale draft someone might open
                # and re-send (which is exactly how the images get stripped).
                # Best-effort: on the mini there is no Gmail token to sweep with
                # (and nothing has created a draft since 2026-07-27).
                if not args.no_replace:
                    _delete_prior_drafts(captain, today)
                send_one(msg)
            elif args.dry_run:
                _OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
                eml = _OUTPUT_DIR / (
                    f"captainship_draft_{captain.key}_{today:%Y%m%d}.eml")
                eml.write_bytes(bytes(msg))
                # Also emit a browser-previewable .html (cid images inlined as
                # data URIs) — an .eml shows blank when dragged into Gmail.
                html = preview.eml_to_html(eml)
                print(f"  ✓ preview written: {eml.name} + {html.name}")
            else:
                # LIVE. Sweep this captain's prior draft for today FIRST, so
                # a re-run replaces instead of accumulating. Delete-then-
                # create (not update) keeps it simple and self-healing: a
                # draft deleted by hand just means nothing to sweep.
                if not args.no_replace:
                    _delete_prior_drafts(captain, today)
                from automations.shared.gmail_draft import create_draft
                res = create_draft(msg)
                print(f"  ✓ draft created: {res}")
        except Exception as e:
            failures += 1
            failed_names.append(captain.display_name)
            import traceback
            print(f"  ✗ {captain.key}: draft not created: "
                  f"{type(e).__name__}: {e}")
            # stdout, not stderr — the orchestrator log tail only keeps stdout,
            # which is why this failure showed up as a bare "exit 1".
            traceback.print_exc(file=sys.stdout)

    if args.dry_run:
        # One page linking today's previews, so review means opening ONE file
        # instead of picking 12 out of a folder full of older dates.
        try:
            from automations.captainship_drafts import review_index
            review_index.build_index(today)
        except Exception as e:
            print(f"  ⚠ review index not written ({type(e).__name__}: {e})")
        # A rebuild that lands AFTER the links are posted invalidates the PDFs
        # the approvers are looking at, and the send refuses every block whose
        # .eml no longer match. That is the whole of what went wrong on
        # 2026-07-31 and 2026-09-10, and both times the missing piece was a
        # human remembering `review_gate --refresh`. Do it here instead.
        # Bookkeeping, so it never fails the build it is attached to.
        try:
            from automations.captainship_drafts import review_gate
            review_gate.refresh_stale_blocks(
                today, [c.key for c in selected],
                logfn=lambda m: print(m, flush=True))
        except Exception as e:
            print(f"  ⚠ review PDFs not re-sealed ({type(e).__name__}: {e}) — "
                  f"run `review_gate.py --refresh` by hand before approving")

    if not (args.skip_sheets or args.skip_tableau):
        record_build(selected, failed_names, dry_run=args.dry_run)

    if failures:
        print(f"\n✗ {failures} captain(s) failed.")
        return 1
    print("\n=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
