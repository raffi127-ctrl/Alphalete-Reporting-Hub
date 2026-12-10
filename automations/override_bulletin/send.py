"""Publish a bulletin — Slack image post + inline-image email.

Two bulletins ship through this one module, because they are the same act with
different artwork and different rooms:

  OVERRIDE (Friday) — `run.py` fills the week column, `build.py` renders it.
  DD / ORGANIZATION (Thursday, --dd) — `dd_data.py` reads the week off
  `Org DDs Ongoing Report`, `dd_build.py` renders TWO pages (the leaders page
  and the by-ICD breakdown), and both go out together.

    python -m automations.override_bulletin.send                    # DRY RUN
    python -m automations.override_bulletin.send --preview          # email Megan only
    python -m automations.override_bulletin.send --send             # the real distro
    python -m automations.override_bulletin.send --dd               # DD bulletin, dry
    python -m automations.override_bulletin.send --dd --preview     # DD to Megan only

NOTHING GOES OUT WITHOUT A FLAG. The default is a dry run: it builds, renders,
resolves the real recipients and prints exactly what would be sent where. That
is deliberate — this is an outward-facing post to the whole org, and the standing
rule is that Megan approves each send.

WHAT GETS SENT
  * Slack — the rendered PNG to #alphalete-sales and #alphalete-lvl1-chat,
    posted AS LUCY (channel posts use the xoxp USER token, per
    slack_metrics_post._client()). Neither bulletin posts in
    #rafs-office-recruiting-11280 any more (Eve, 2026-09-11).
  * Email — from alphaletereporting@gmail.com to the "Alphalete Org Owners" and
    "Bulletins" contact groups, subject "Alphalete Organization Override Bulletin
    WE m.d".

WHY THE EMAIL SENDS THE PNG, NOT THE BULLETIN HTML
  build_html embeds the logo and every headshot as `data:` URIs. That is right
  for a local file and for the Slack render, but Gmail STRIPS data: image URIs
  from received mail — the bulletin would arrive as a page of broken images. So
  the email carries the same rendered PNG as an inline `cid:` image (Megan:
  inline, not an attachment), which is also exactly what the Slack post shows.
  The DD bulletin carries two of them, one per page, in the same message.

WHAT STOPS A DD SEND
  `dd_data.load()` returns `blocking` — the problems that mean a number on the
  page is WRONG rather than merely incomplete (a leader off its published figure,
  a podium list that fails its cross-check, Credico not folded in). --send
  refuses while any of those stand. A dry run and --preview still build and show
  the pages, because looking at a broken one is how it gets fixed. --force sends
  anyway, and says so.

IDEMPOTENCY
  launchd fires the weekly passes every 25 minutes. A send records the week it
  published; a later pass for the same week refuses to send again unless
  --force. Without that, a retry after a slow pass double-posts to the whole org.
  The two bulletins keep SEPARATE state files, so sending one never marks the
  other as done.
"""
from __future__ import annotations

import argparse
import smtplib
import ssl
import sys
from email.message import EmailMessage
from email.utils import make_msgid
from html import escape
from pathlib import Path

from automations.override_bulletin import build as B
from automations.override_bulletin import fill as F

# Slack targets — Lucy must be a member of every room listed.
# 2026-08-22 (Raf): #rafs-office-recruiting (C06881A7WLV) is being RETIRED —
# dropped from BOTH lists; #rafs-office-recruiting-11280
# (C0AUAS88FGW, private, lucy_reporting is a member) replaced it 2026-08-20.
# Set OVERRIDE_BULLETIN_CHANNEL_ID to a scratch channel to test a real post
# safely; it replaces ALL the real channels (same knob as pnl_office).
# Eve 2026-08-07: the override bulletin posts to the SAME rooms as the
# Organization (DD) bulletin — #alphalete-lvl1-chat was the one it was missing.
# Eve 2026-09-11: BOTH bulletins STOP posting to #rafs-office-recruiting-11280
# (C0AUAS88FGW) — dropped from this list and from DD_CHANNELS below. The two
# lists are identical again, but keep them SEPARATE: they are two different
# sends and have diverged before.
CHANNELS = [
    ("#alphalete-sales",        "C068PH3RFSM"),
    ("#alphalete-lvl1-chat",    "C09JG28CD27"),
]
# DD bulletin rooms — DD_SOURCES.md: the VA posted it to #alphalete-sales and
# #alphalete-lvl1-chat, and Megan also lists the recruiting room. Every id
# was resolved against the workspace on 2026-07-24, not copied from a doc.
# Eve 2026-09-11: #rafs-office-recruiting-11280 (C0AUAS88FGW) is OUT of this
# list too — NEITHER bulletin posts in Raf's office room any more (the Override
# came out earlier the same day). Lucy STAYS in the channel: bg_check_sync,
# digi_docs, headshots and the new-start threads all still post there.
DD_CHANNELS = [
    ("#alphalete-sales",        "C068PH3RFSM"),
    ("#alphalete-lvl1-chat",    "C09JG28CD27"),
]
# Preview recipient for --preview (Megan only, before the distro goes live).
PREVIEW_TO = ["Meganhidalgo1191@gmail.com"]
# Soft-launch distro for --test: email only / no Slack, before flipping to the
# full org distro. Megan 2026-07-30 narrowed it to just Megan / Raf / Carlos
# (dropped Eve/alphaletereporting@) for the tomorrow review send.
TEST_TO = ["Meganhidalgo1191@gmail.com", "raffi127@gmail.com",
           "CarlosHidalgo349@gmail.com"]

STATE_DIR = Path.home() / ".config" / "recruiting-report"
STATE_PATH = STATE_DIR / "override_bulletin_last_sent.txt"
DD_STATE_PATH = STATE_DIR / "dd_bulletin_last_sent.txt"
# Separate state for the soft-launch test send, so a week of test emails never
# marks the real distro as "already sent".
DD_TEST_STATE_PATH = STATE_DIR / "dd_bulletin_test_last_sent.txt"
# "Up and Coming RCs and NCs" — the email-only companion sent right after the DD
# bulletin (own idempotency state, separate test state).
RCS_STATE_PATH = STATE_DIR / "rcs_ncs_last_sent.txt"
RCS_TEST_STATE_PATH = STATE_DIR / "rcs_ncs_test_last_sent.txt"

# ---------------------------------------------------------------------------
# ONE-OFF NOTE — DELETE THE ENTRY ONCE ITS WEEK HAS GONE OUT.
# ---------------------------------------------------------------------------
# A line of plain text above the images in the DD bulletin email, for the weeks
# where the send itself needs an explanation — a re-send after the figures were
# corrected, say. KEYED BY WEEK on purpose: Eve asks for it "por única vez", and
# a bare flag would either need remembering next Thursday or quietly ride along
# on every future send. Keyed this way it expires by itself when the week rolls.
#
# 8.2.26 (Eve, 2026-08-07): the bulletin went out Thursday 8/6, then numbers were
# adjusted, so the org gets a corrected copy of the same week.
DD_ONE_OFF_NOTES = {
    "8.2.26": ("Hi, team! Please consider this last version of the "
               "Organizational Bulletin received yesterday as some numbers were "
               "adjusted. Thanks and sorry for the inconvenience."),
}


# Same idea for the "Up and Coming RCs and NCs" email. 12.6.26 (Eve,
# 2026-12-10): re-sent after Jacob Dover was added to Salik's and Hammad's org
# lists (Salik asked why his org wire left him out).
RCS_ONE_OFF_NOTES = {
    "12.6.26": ("Hi, team! Please consider this last version of the Up and "
                "Coming RCs and NCs received earlier today, as some numbers were "
                "adjusted. Thanks and sorry for the inconvenience."),
}


def rcs_one_off_note(week_label):
    """The one-off note for this week's RCs/NCs email, or ""."""
    return RCS_ONE_OFF_NOTES.get((week_label or "").strip(), "")


def dd_one_off_note(week_label):
    """The one-off note for this week, or "" — see DD_ONE_OFF_NOTES."""
    return DD_ONE_OFF_NOTES.get((week_label or "").strip(), "")


def _channels(dd=False):
    """Real channels, or a single scratch channel if the env override is set."""
    import os
    scratch = os.environ.get(
        "DD_BULLETIN_CHANNEL_ID" if dd else "OVERRIDE_BULLETIN_CHANNEL_ID")
    if scratch:
        return [("scratch ({})".format(scratch), scratch)]
    return DD_CHANNELS if dd else CHANNELS


def already_sent(week_label, state_path=None):
    try:
        return (state_path or STATE_PATH).read_text(
            encoding="utf-8").strip() == (week_label or "").strip()
    except OSError:
        return False


def mark_sent(week_label, state_path=None):
    p = state_path or STATE_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(week_label or "", encoding="utf-8")


def recipients(groups=None):
    """(emails, missing) for the distro contact groups.

    A group name that doesn't resolve is returned rather than skipped: silently
    emailing one of two groups looks exactly like a successful send."""
    from automations.shared.contacts_auth import expand_groups
    return expand_groups(list(groups or B.EMAIL_GROUPS))


def build_email(png_paths, week_label, to_addrs, subject=None, title=None,
                note=None):
    """The distro email: subject + one inline cid: image PER PAGE.

    `png_paths` takes a single path or a list — the override bulletin is one
    page, the DD bulletin is two, and both arrive as inline images in one
    message rather than as attachments (Megan) or as data: URIs (Gmail strips
    those, which is the whole reason this renders to PNG at all).

    `note` is a line of body text ABOVE the images — see DD_ONE_OFF_NOTES. It
    goes in the plain-text part too: a recipient reading on a client that shows
    text only would otherwise get a corrected bulletin with no word of why."""
    if isinstance(png_paths, (str, Path)):
        png_paths = [png_paths]
    subject = subject or B.email_subject(week_label)
    title = title or "Alphalete Organization Override Bulletin"
    msg = EmailMessage()
    msg["From"] = B.EMAIL_FROM
    msg["To"] = ", ".join(to_addrs)
    msg["Subject"] = subject
    cids = [make_msgid()[1:-1] for _ in png_paths]
    # CENTRED, and sized to the render (Megan 2026-07-24: "I don't like all the
    # blank space on the right"). The page renders 1180 CSS px wide, so capping
    # at 1000 both shrank the figures AND left the bulletin pinned to the left of
    # a full-width black block — the dead space she saw. A centring <table> is
    # what actually works in Gmail/Outlook; `margin:0 auto` alone does not.
    imgs = "".join(
        '<img src="cid:{}" width="1180" style="width:100%;max-width:1180px;'
        'height:auto;display:block;border:0">'.format(c)
        for c in cids)
    # Its own row above the images, white on the black ground so it reads as part
    # of the bulletin rather than as a stray line the client tacked on.
    note_row = ("" if not note else
                '<tr><td align="left" style="padding:18px 4px 14px 4px;'
                'font-family:Arial,Helvetica,sans-serif;font-size:16px;'
                'line-height:24px;color:#ffffff">{}</td></tr>'.format(
                    escape(note)))
    html = ('<div style="font-family:Arial,Helvetica,sans-serif;background:#000;'
            'padding:0;margin:0">'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'border="0" style="background:#000;border-collapse:collapse">'
            '<tr><td align="center" style="padding:0">'
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
            'style="width:100%;max-width:1180px;border-collapse:collapse">'
            '{}'
            '<tr><td style="padding:0">{}</td></tr>'
            '</table></td></tr></table></div>'.format(note_row, imgs))
    msg.set_content(
        "{}{} — week ending {}.\n"
        "This email is best viewed in an HTML email client.".format(
            "{}\n\n".format(note) if note else "", title, week_label))
    msg.add_alternative(html, subtype="html")
    part = msg.get_payload()[-1]
    for cid, p in zip(cids, png_paths):
        part.add_related(Path(p).read_bytes(), "image", "png",
                         cid="<{}>".format(cid))
    return msg


def send_email(msg, *, report_id: str = ""):
    """Mail it -- and note the delivery, so a clean send can close its own
    corrections ticket (2026-10-20: RCs & NCs went out at 4:37pm and its
    ticket stayed open; this private SMTP path never reached the ledger)."""
    from automations.scheduled_6_days_out.email_send import (
        FROM_ADDR, SMTP_HOST, SMTP_PORT, app_password)
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:                       # pragma: no cover - mini has certifi
        ctx = ssl.create_default_context()
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ctx) as s:
        s.login(FROM_ADDR, app_password())
        s.send_message(msg)
    try:
        from automations.shared import delivery_ledger
        delivery_ledger.record("email", str(msg.get("To", "")),
                               report_id=report_id or None,
                               detail=str(msg.get("Subject", "")))
    except Exception:  # noqa: BLE001 — never break a send
        pass


def post_slack(png_paths, caption, filenames, channels=None):
    """Upload the page(s) to each target channel as Lucy, one message each.

    Multi-page bulletins go up as a single message per channel (`file_uploads`),
    not one message per page — two posts in a row read as two bulletins."""
    from automations.shared import slack_metrics_post as smp
    if isinstance(png_paths, (str, Path)):
        png_paths, filenames = [png_paths], [filenames]
    ups = [{"file": str(p), "filename": f} for p, f in zip(png_paths, filenames)]
    client = smp._client()
    out = []
    for name, cid in (channels if channels is not None else _channels()):
        resp = client.files_upload_v2(channel=cid, file_uploads=ups,
                                      initial_comment=caption)
        out.append({"channel": name, "id": cid, "ok": resp.get("ok")})
    return out


CORRECTIONS_CHANNEL = "#claudecorrections-and-requests"

# One thread PER KIND OF GAP (Eve 2026-08-14). A bulletin that can't send three
# weeks running is one thread with two replies; but "didn't send at all" and
# "sent, with holes" are different stories and never share a thread — and the DD
# bulletin's block is not the RCs/NCs board's block.
INC_DD_BLOCKED = "dd-bulletin-hard-block"
INC_DD_GAPS = "dd-bulletin-data-gap"
INC_RCNC_BLOCKED = "rcnc-bulletin-hard-block"

# How many prior weeks decide whether a blank cell is that row's NORMAL state.
ROUTINE_LOOKBACK = 3


def _blank_is_routine(row, lookback=ROUTINE_LOOKBACK):
    """Is this row's empty week cell its ordinary state rather than a gap?

    Not every captain/program row is weekly. Carlos' and Colten's Special
    Override is a RETAIL-PERIOD item: it posts at period end and shows on the
    first week of the next period, so it is legitimately blank ~3 weeks out of
    4 (6.21 and 7.19 carried money; 6.28, 7.5, 7.12, 7.26 and 8.2 did not).
    Flagging that as "not yet posted" fired the same two names at Eve nearly
    every week and told her to re-send with --force for money that was never
    coming (2026-08-07). Raf's special IS weekly, so his blank still flags.

    Decided from the row's own history, not a name list — a new period-based
    row needs no code change, and a weekly row that goes quiet still shouts."""
    prior = (row.get("series") or [])[1:1 + lookback]
    if len(prior) < lookback:
        return False                    # too little history to call it routine
    return sum(1 for v in prior if v is None) >= 2


def _week_has_pending_marker(ws, week_label):
    """True if this week's column carries a RED P#-YYYY marker — the sheet's own
    way of saying 'money is expected here and has not landed'. On such a week a
    routine blank IS a gap, so the alert must fire anyway. Best-effort: if the
    markers can't be read, assume no marker and fall back to the history rule."""
    try:
        from automations.override_bulletin import markers as M
        return any(m.get("pending") and (m.get("week") or "").strip() == week_label
                   for m in M.read_markers(ws))
    except Exception as e:  # noqa: BLE001 — a marker read must never affect a send
        print("⚠ could not read markers ({}: {})".format(
            type(e).__name__, str(e)[:100]))
        return False


def alert_corrections(text, incident=None):
    """Post a data-gap heads-up to #claudecorrections-and-requests (Megan
    2026-07-30: look for all data each week; if something isn't there, notify us
    in Slack but still send). Best-effort — a failed alert never stops the send.

    `incident` is a key PER KIND OF GAP (Eve 2026-08-14): a bulletin blocked
    three weeks running is one thread with two replies, not three posts — but a
    hard block and a sent-with-gaps are different stories and keep their own."""
    try:
        from automations.shared import slack_metrics_post as smp
        posted = None
        if incident:
            try:
                from automations.shared import incident_thread as inc
                lines = text.split("\n")
                posted = inc.open_or_followup(key=incident, title=lines[0],
                                              body=lines[1:],
                                              channel=CORRECTIONS_CHANNEL)
            except Exception as e:  # noqa: BLE001 — fall back to a plain post
                print("⚠ incident thread unavailable ({}: {})".format(
                    type(e).__name__, str(e)[:80]))
        if not posted:
            # Channel gets the one-liner even on this fallback path; the full
            # alert follows in the thread (Megan 2026-08-18).
            from automations.shared import alert_thread as _at
            lines = text.split("\n")
            head = _at.headline(lines[0], lines[1:])
            resp = smp._client().chat_postMessage(channel=CORRECTIONS_CHANNEL,
                                                  text=head)
            if not _at.same_story(head, lines):
                for msg in _at.chunk(lines):
                    smp._client().chat_postMessage(
                        channel=CORRECTIONS_CHANNEL, text=msg,
                        thread_ts=resp.get("ts"))
        print("posted data-gap alert to {}".format(CORRECTIONS_CHANNEL))
        return True
    except Exception as e:  # noqa: BLE001
        print("⚠ could not post corrections alert ({}: {})".format(
            type(e).__name__, str(e)[:120]))
        return False


def caption_for(week_label):
    md = ".".join((week_label or "").split(".")[:2])
    return "🏆 Alphalete Organization Override Bulletin — WE {}".format(md)


def dd_subject(week_label):
    """The DD bulletin's subject, matching the VA's real send verified against
    alphaletereporting@gmail.com on 2026-07-23: 'Alphalete Organization Bulletin
    WE 7.19' — no year, same WE m.d shape as the override subject."""
    md = ".".join((week_label or "").split(".")[:2])
    return "Alphalete Org Bulletin WE {}".format(md)


def dd_caption(week_label):
    md = ".".join((week_label or "").split(".")[:2])
    return "🏆 Alphalete Organization Bulletin — WE {}".format(md)


def rcs_ncs_subject(week_label):
    md = ".".join((week_label or "").split(".")[:2])
    return "Alphalete Up and Coming RCs and NCs - WE {}".format(md)


def send_dd(*, do_send=False, preview=False, test=False, force=False,
            notify=False, to=None, out_dir=None, credico="auto"):
    """Build → render → (optionally) publish the DD / Organization bulletin.

    Two pages: the leaders page and the by-ICD breakdown. Dry run by default —
    do_send=False and preview=False builds everything, resolves every recipient
    and prints what would go where, but nothing leaves the machine.

    `test` is the soft-launch mode: recipients are the 4-person TEST_TO group and
    NOTHING posts to Slack (email only). Combine with --send to actually email
    them; the scheduled Thursday send runs `--dd --test --send` for the first
    week before the full distro is turned on."""
    from automations.override_bulletin import dd_build as DB
    from automations.override_bulletin import dd_data as D

    d = D.load(credico=credico)
    out = Path(out_dir) if out_dir else DB.OUT_DIR
    week_label = d["weeks"][0] if d["weeks"] else ""
    md = ".".join(week_label.split(".")[:2]) or "unknown"
    html_paths = DB.build(out_dir=out, data=d)
    png_paths = DB.render_png(html_paths, out_dir=out,
                              stem="Organization-Bulletin-WE-{}".format(md))
    names = [p.name for p in png_paths]

    subject, caption = dd_subject(week_label), dd_caption(week_label)
    if to:                                 # explicit recipient override (a one-off
        to_addrs, missing = list(to), []   # small-audience send, e.g. tomorrow's
    elif preview:                          # Raf/Carlos/Megan run)
        to_addrs, missing = list(PREVIEW_TO), []
    elif test:
        to_addrs, missing = list(TEST_TO), []
    else:
        to_addrs, missing = recipients()
    # A custom `to` is a small-audience email, so keep Slack off unless it's a
    # real full-distro send.
    slack_on = do_send and not test and not to

    print("\nweek        : {}".format(week_label))
    print("headline    : ${:,.2f} across {} active ICDs".format(
        d["headline"] or 0.0, d["org_count"]))
    print("leaders     : {}".format(", ".join(
        "{} ${:,.0f}".format(p["name"].split()[0], p["week"]) for p in d["podium"])))
    print("pages       : {}".format(", ".join(str(p) for p in png_paths)))
    print("subject     : {}".format(subject))
    if dd_one_off_note(week_label):
        print("body note   : {}".format(dd_one_off_note(week_label)))
    print("mode        : {}".format("TEST (email only, no Slack)" if test
                                    else "preview" if preview else "full distro"))
    print("slack       : {}".format("(none — test/preview)" if not slack_on else
          ", ".join("{} ({})".format(n, c) for n, c in _channels(dd=True))))
    print("email to    : {} address(es)".format(len(to_addrs)))
    for a in to_addrs:
        print("    • {}".format(a))
    if missing:
        print("⚠ contact group(s) NOT FOUND: {} — the distro is INCOMPLETE".format(
            ", ".join(missing)))

    # build() already listed every problem above, ✗ for blocking and · for the
    # rest — repeating them here would just push the recipient list off screen.
    blocking = d.get("blocking") or []
    print("blocking    : {}".format(
        "none" if not blocking else "{} ✗ above — --send is refused".format(
            len(blocking))))

    if not (do_send or preview):
        print("\nDRY RUN — nothing posted, nothing emailed. "
              "Re-run with --dd --preview (email Megan only), --dd --test --send "
              "(email the 4-person soft-launch group), or --dd --send.")
        return {"published": False, "dry_run": True, "week": week_label,
                "png": [str(p) for p in png_paths], "to": to_addrs,
                "missing": missing, "blocking": blocking}

    # Data-gap alert (Megan 2026-07-30): look for all data each week; if a source
    # isn't in yet (Credico pending, a missing DD row, a stale week), post a
    # heads-up to #claudecorrections-and-requests — but STILL send. Credico's own
    # timing is unpredictable, so it must never hold the whole org bulletin.
    # HARD block — a stale week or an empty current week means the WHOLE bulletin
    # is wrong. It NEVER sends, not with --notify, not with --force. This is the
    # "what happened 7/30 must never happen again" guarantee (Megan 2026-07-30):
    # it refuses and alerts, so a wrong week is a no-send + a Slack heads-up.
    hard = d.get("hard_block") or []
    if hard and do_send:
        alert_corrections("⛔ DD Bulletin NOT SENT WE {} — {}".format(
            week_label, hard[0]), incident=INC_DD_BLOCKED)
        print("\n⛔ HARD BLOCK — NOT SENDING ({} problem(s)):".format(len(hard)))
        for h in hard:
            print("   {}".format(h))
        return {"published": False, "reason": "hard block", "week": week_label,
                "hard_block": hard}

    gaps = list(blocking)
    if d.get("credico_pending"):
        gaps.append("Credico not available this week — bulletin sent without it, "
                    "re-send to fold it in once it posts")
    if do_send and notify and gaps:
        alert_corrections("⚠ DD Bulletin WE {} sent with data gap(s):\n• {}".format(
            week_label, "\n• ".join(gaps[:10])), incident=INC_DD_GAPS)

    # A blocking problem means a figure ON THE PAGE is wrong, not just short.
    # In NOTIFY (go-live) mode we alert and send anyway (above); otherwise the
    # org does not see it until it is fixed or someone overrides with --force.
    if blocking and do_send and not force and not notify:
        print("\nREFUSING TO SEND — {} blocking problem(s) above. Fix them, pass "
              "--force, or use --notify to alert-and-send.".format(len(blocking)))
        return {"published": False, "reason": "blocking problems",
                "week": week_label, "blocking": blocking}
    if blocking and do_send and (force or notify):
        print("\n⚠ publishing with {} blocking problem(s) — alerted to {}.".format(
            len(blocking), CORRECTIONS_CHANNEL))
    if missing and do_send:
        raise SystemExit("refusing to send: contact group(s) missing: {}. Fix the "
                         "group name(s) in alphaletereporting@gmail.com's contacts "
                         "or pass the groups explicitly.".format(", ".join(missing)))
    state_path = DD_TEST_STATE_PATH if test else DD_STATE_PATH
    if do_send and already_sent(week_label, state_path) and not force:
        print("\nALREADY SENT for {} ({}) — not sending again (pass --force to "
              "override).".format(week_label, "test" if test else "full"))
        return {"published": False, "reason": "already sent", "week": week_label}

    result = {"week": week_label, "png": [str(p) for p in png_paths],
              "to": to_addrs, "blocking": blocking, "test": test}
    if slack_on:
        result["slack"] = post_slack(png_paths, caption, names,
                                     channels=_channels(dd=True))
        for r in result["slack"]:
            print("posted to {} ok={}".format(r["channel"], r.get("ok")))
    else:
        print("\n({} — Slack post skipped, email only)".format(
            "test" if test else "preview"))

    send_email(build_email(png_paths, week_label, to_addrs, subject=subject,
                           title="Alphalete Org Bulletin",
                           note=dd_one_off_note(week_label)), report_id="dd_bulletin")
    print("emailed {} recipient(s): {}".format(len(to_addrs), subject))
    if do_send and not to:                 # a custom `to` is a one-off — don't
        mark_sent(week_label, state_path)  # burn the week's send-state on it
    result["published"] = True
    # It went out. Close a block/gap thread from an earlier week so the channel
    # records the recovery, not just the failure (Eve 2026-08-14). No gaps this
    # week is what closes the gap thread — sending WITH gaps already replied in
    # it above, so the two can't contradict each other.
    if do_send:
        _close_gap_incidents(week_label, gaps_this_week=bool(gaps))
    return result


def _close_gap_incidents(week_label, *, gaps_this_week, rcnc=False):
    """Close the data-gap / hard-block threads once a bulletin sends clean."""
    try:
        from automations.shared import incident_thread as inc
        detail = "_WE {} went out.".format(week_label)
        if rcnc:
            inc.resolve_if_open(INC_RCNC_BLOCKED, what="*RCs/NCs board*",
                                detail=detail + "_",
                                channel=CORRECTIONS_CHANNEL)
            return
        inc.resolve_if_open(INC_DD_BLOCKED, what="*DD Bulletin*",
                            detail=detail + "_", channel=CORRECTIONS_CHANNEL)
        if not gaps_this_week:
            inc.resolve_if_open(INC_DD_GAPS, what="*DD Bulletin data gaps*",
                                detail=detail + " Every source was in._",
                                channel=CORRECTIONS_CHANNEL)
    except Exception as e:  # noqa: BLE001 — never let this touch the send
        print("⚠ couldn't close the gap thread(s) ({}: {})".format(
            type(e).__name__, str(e)[:80]))


def send_rcs_ncs(*, do_send=False, preview=False, test=False, force=False,
                 notify=False, to=None, out_dir=None):
    """Publish the "Up and Coming RCs and NCs" infographic — EMAIL ONLY, never
    Slack (Megan/Eve: same distros as the DD bulletin, no Slack, no body). Built
    right after the DD bulletin; it reuses dd_data for the wire figures + week, so
    it inherits the DD hard_block — a wrong/empty DD week never sends a bogus board
    either. Default is a dry run; --preview = Megan only, --test = the 4-person
    group, --send = the full distros. Own idempotency state."""
    from automations.override_bulletin import rcs_ncs_build as RB
    from automations.override_bulletin import rcs_ncs_data as R
    from automations.override_bulletin import dd_data as D
    out = Path(out_dir) if out_dir else RB.OUT_DIR

    dd = D.load()                      # drives wire + week; carries hard_block
    data = R.load(dd=dd)
    png = RB.render_png(RB.build(data=data, out_dir=out), out_dir=out)
    week_label = data["week"]
    subject = rcs_ncs_subject(week_label)

    if to:
        to_addrs, missing = list(to), []
    elif preview:
        to_addrs, missing = list(PREVIEW_TO), []
    elif test:
        to_addrs, missing = list(TEST_TO), []
    else:
        to_addrs, missing = recipients()

    hard = dd.get("hard_block") or []
    print("\nRCs/NCs   : week {}".format(week_label))
    print("subject   : {}".format(subject))
    print("email to  : {} address(es){}".format(
        len(to_addrs), "" if not missing else " (⚠ groups missing: {})".format(
            ", ".join(missing))))
    print("hard-block: {}".format("none" if not hard else hard[0]))
    if rcs_one_off_note(week_label):
        print("body note : {}".format(rcs_one_off_note(week_label)))

    if not (do_send or preview):
        print("DRY RUN — nothing sent.")
        return {"published": False, "dry_run": True, "week": week_label,
                "png": str(png), "to": to_addrs}

    # A wrong/empty DD week means the board's wire figures are wrong too — never
    # send it, alert instead (same guarantee as the DD bulletin).
    if hard and do_send:
        alert_corrections("⛔ RCs/NCs NOT SENT WE {} — {}".format(week_label, hard[0]),
                          incident=INC_RCNC_BLOCKED)
        print("⛔ HARD BLOCK — NOT SENDING: {}".format(hard[0]))
        return {"published": False, "reason": "hard block", "week": week_label}
    if missing and do_send:
        raise SystemExit("refusing: contact group(s) missing: {}".format(
            ", ".join(missing)))

    state = RCS_TEST_STATE_PATH if test else RCS_STATE_PATH
    if do_send and not to and already_sent(week_label, state) and not force:
        print("ALREADY SENT for {} — not sending again.".format(week_label))
        return {"published": False, "reason": "already sent", "week": week_label}

    send_email(build_email(str(png), week_label, to_addrs, subject=subject,
                           title="Alphalete Up and Coming RCs and NCs",
                           note=rcs_one_off_note(week_label)), report_id="rcs_ncs")
    print("emailed {} recipient(s): {}".format(len(to_addrs), subject))
    if do_send and not to:
        mark_sent(week_label, state)
    if do_send:
        _close_gap_incidents(week_label, gaps_this_week=False, rcnc=True)
    return {"published": True, "week": week_label, "png": str(png), "to": to_addrs}


def send(*, tab=None, do_send=False, preview=False, test=False, force=False,
         out_dir=None):
    """Build → render → (optionally) publish. Returns a summary dict.

    do_send=False and preview=False is a DRY RUN: everything is built and every
    recipient resolved, but nothing leaves the machine.

    `test` is the soft-launch mode (Megan 2026-07-25): email the 4-person TEST_TO
    group (Megan, Eve, Carlos, Raf) and post NOTHING to Slack — a week of preview
    to the leaders before the full-org distro. Combine with do_send to email.

    The bulletin renders OUR OWN fill — the SANDBOX copy tab that
    override_bulletin.run fills from the real sources — NOT the VA's live tab.
    Her tab is a REFERENCE for comparison, not a data source; rendering it would
    just re-publish her work (Megan 2026-07-25). Pass tab=F.LIVE_TAB only once we
    have actually taken the live tab over."""
    tab = tab or F.SANDBOX_TAB
    out_dir = Path(out_dir) if out_dir else B.OUT_DIR

    # One read of the tab, not two — build() would re-read it for the same rows.
    week_labels, combined, regular, captainship, program = B.read_data(tab)
    week_label = week_labels[0] if week_labels else ""
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / "override-bulletin.html"
    html_path.write_text(
        B.build_html(week_labels, combined, regular, captainship, program),
        encoding="utf-8")
    print("built {} (week {!r}; combined {}, captainship {}, program {})".format(
        html_path, week_label, len(combined), len(captainship), len(program)))
    png_name = "Override-Bulletin-WE-{}.png".format(
        ".".join(week_label.split(".")[:2]) or "unknown")
    png_path = B.render_png(html_path, out_dir / png_name)

    # The bulletin must reflect a FILLED week. Publishing a rolled-but-empty
    # column would send the whole org a bulletin of blanks.
    from automations.recruiting_report import fill as _fill
    ws = _fill._client().open_by_key(F.WORKBOOK_ID).worksheet(tab)
    if week_label and not F.week_is_filled(ws, week_label):
        print("REFUSING: {} is not filled on {!r} — nothing to publish".format(
            week_label, tab))
        return {"published": False, "reason": "week not filled", "week": week_label}

    # week_is_filled only asks whether the column has SOME data — a week can sail
    # through it while an entire COMPONENT is missing. That is not hypothetical:
    # on Fri 2026-07-24 the live 7.19 column was filled with regular overrides
    # while all five DD-sourced captain bonuses and Raf's special were blank,
    # because the Tableau views feeding them were down. The bulletin then read
    # "$57,749 this week" against $147,901, with five captains at $0 and steep
    # fake declines on every card. Blank sub-rows now surface as series=None
    # (see build.read_data), so we can refuse to publish that to the org.
    blank_rows = [r for r in (captainship + program) if r.get("week") is None]
    unsourced = [r["name"] for r in blank_rows]
    # Split the blanks: a REAL gap (a weekly figure that failed to arrive) from a
    # ROUTINE one (a period-based row on a week it never carries money). Only the
    # real gaps are worth pinging Slack about — see _blank_is_routine.
    marker_pending = _week_has_pending_marker(ws, week_label) if blank_rows else False
    gaps = [r["name"] for r in blank_rows
            if marker_pending or not _blank_is_routine(r)]
    routine = [n for n in unsourced if n not in gaps]
    if unsourced:
        print("\n⚠ CAPTAINSHIP/PROGRAM not sourced for {} ({}): {}".format(
            week_label, len(unsourced), ", ".join(unsourced)))
        print("  Their weekly cells are BLANK, so every total above is short by "
              "their captain/special money.")
    if routine:
        print("  routine (blank most weeks — period-based, not a gap): {}".format(
            ", ".join(routine)))
    if marker_pending:
        print("  a RED P#-YYYY marker sits on {} — every blank counts as a gap "
              "this week.".format(week_label))

    subject = B.email_subject(week_label)
    caption = caption_for(week_label)
    slack_on = do_send and not test and not preview   # test/preview = email-only
    if preview:
        to_addrs, missing = list(PREVIEW_TO), []
    elif test:
        to_addrs, missing = list(TEST_TO), []
    else:
        to_addrs, missing = recipients()

    print("\nweek        : {}".format(week_label))
    print("source tab  : {!r}".format(tab))
    print("image       : {}".format(png_path))
    print("subject     : {}".format(subject))
    print("mode        : {}".format(
        "test (4-person soft launch, email only)" if test
        else "preview (Megan only)" if preview else "FULL distro + Slack"))
    print("slack       : {}".format(
        ", ".join("{} ({})".format(n, c) for n, c in _channels())
        if slack_on else "(none — {})".format("test" if test else "preview/dry")))
    print("email to    : {} address(es)".format(len(to_addrs)))
    for a in to_addrs:
        print("    • {}".format(a))
    if missing:
        print("⚠ contact group(s) NOT FOUND: {} — the distro is INCOMPLETE".format(
            ", ".join(missing)))

    print("captain/spec: {}".format(
        "all sourced" if not unsourced
        else "{} still $0 — will send anyway (matches the VA)".format(len(unsourced))))

    if not (do_send or preview):
        print("\nDRY RUN — nothing posted, nothing emailed. Re-run with --preview "
              "(email Megan only), --test --send (email the 4-person soft-launch "
              "group), or --send (full distro + Slack).")
        return {"published": False, "dry_run": True, "week": week_label,
                "png": str(png_path), "to": to_addrs, "missing": missing,
                "unsourced": unsourced}
    # Missing captain/special rows are a WARNING, not a blocker. The VA sends the
    # bulletin on schedule whether or not the captain bonuses have posted yet —
    # the numbers fill in over the following days — and Megan's rule (2026-07-24)
    # is to match her: "if the VA sent it out without the info then we would also
    # send it." Every send is still Megan-triggered (dry-run default), so this is
    # a heads-up, not a gate. It's the same $0-captain state she reviewed and
    # signed off on.
    if unsourced and do_send:
        print("\n⚠ publishing with {} captain/special row(s) still $0 (not yet "
              "posted): {}. Matches the VA, who sends on schedule regardless; "
              "the numbers update as they land.".format(
                  len(unsourced), ", ".join(unsourced)))
    if missing and do_send:
        raise SystemExit("refusing to send: contact group(s) missing: {}. Fix the "
                         "group name(s) in alphaletereporting@gmail.com's contacts "
                         "or pass the groups explicitly.".format(", ".join(missing)))
    if do_send and already_sent(week_label) and not force:
        print("\nALREADY SENT for {} — not sending again (pass --force to "
              "override).".format(week_label))
        return {"published": False, "reason": "already sent", "week": week_label}

    result = {"week": week_label, "png": str(png_path), "to": to_addrs, "test": test}
    if slack_on:
        result["slack"] = post_slack(png_path, caption, png_name)
        for r in result["slack"]:
            print("posted to {} ok={}".format(r["channel"], r.get("ok")))
    else:
        print("\n(email only — no Slack)")

    send_email(build_email(png_path, week_label, to_addrs), report_id="override_bulletin")
    print("emailed {} recipient(s): {}".format(len(to_addrs), subject))
    # FLAG GAPS (Megan 2026-07-30 "send fast, flag gaps"): we send with whatever's
    # in — like the VA — but post a heads-up to #claudecorrections-and-requests
    # listing any captain/program numbers that hadn't posted yet, so someone can
    # re-send with --force once they land. Best-effort; a failed alert never
    # affects the send that already went.
    # `gaps`, not `unsourced`: a period-based row that is blank most weeks is not
    # a gap, and alerting on it cried wolf at Eve nearly every week with the same
    # two names and advice to re-send for money that was never coming.
    if gaps and do_send:
        try:
            from automations.shared import slack_metrics_post as smp
            smp._client().chat_postMessage(
                channel="#claudecorrections-and-requests",
                text=("⚠ Override Bulletin WE {} sent (to {}) with {} captain/"
                      "program number(s) not yet posted: {}. Re-send with --force "
                      "once they land to fold them in.".format(
                          week_label, "test group" if test else "full distro",
                          len(gaps), ", ".join(gaps))))
            print("posted gap heads-up to #claudecorrections-and-requests")
        except Exception as e:  # noqa: BLE001
            print("⚠ gap alert failed ({}: {})".format(type(e).__name__, str(e)[:120]))
    elif unsourced and do_send:
        print("no gap alert — all {} blank row(s) are routine: {}".format(
            len(routine), ", ".join(routine)))
    if do_send:                                   # test or full — record the week
        mark_sent(week_label)
    result["published"] = True
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Publish a bulletin (dry run unless --send/--preview)")
    ap.add_argument("--dd", action="store_true",
                    help="publish the DD / Organization bulletin (two pages) "
                         "instead of the Override Bulletin")
    ap.add_argument("--tab", default=F.SANDBOX_TAB,
                    help="tab to build the bulletin from. Default is the SANDBOX "
                         "copy tab — OUR fill from the real sources. The VA's live "
                         "tab is a reference, not a source; pass it explicitly only "
                         "after we take the live tab over. Override bulletin only.")
    ap.add_argument("--send", action="store_true",
                    help="REALLY publish: Slack every channel + email both groups")
    ap.add_argument("--preview", action="store_true",
                    help="email Megan only, post nothing to Slack")
    ap.add_argument("--test", action="store_true",
                    help="soft launch: email the 4-person TEST_TO group "
                         "(Megan, Eve, Carlos, Raf), no Slack. Combine with "
                         "--send to actually email them. Works for both bulletins.")
    ap.add_argument("--force", action="store_true",
                    help="send again even though this week was already sent — "
                         "and, for --dd, publish despite blocking problems")
    ap.add_argument("--no-credico", action="store_true",
                    help="--dd: read the DD tab as it stands, without folding "
                         "Credico in (diagnostic; never for a real send)")
    ap.add_argument("--notify", action="store_true",
                    help="--dd go-live: alert #claudecorrections on any data gap "
                         "(Credico pending / missing row / stale week) and send "
                         "anyway, instead of refusing")
    ap.add_argument("--rcs-ncs", dest="rcs_ncs", action="store_true",
                    help="publish the 'Up and Coming RCs and NCs' infographic "
                         "(email only, no Slack) — the companion sent right after "
                         "the DD bulletin")
    ap.add_argument("--out-dir", default=None)
    a = ap.parse_args(argv)
    if a.send and a.preview:
        raise SystemExit("--send and --preview are mutually exclusive")
    if a.no_credico and not a.dd:
        raise SystemExit("--no-credico only applies to --dd")
    if a.test and a.preview:
        raise SystemExit("--test and --preview are mutually exclusive")
    # EXIT CODE = DID IT ACTUALLY GO OUT. A refusal (hard block, blocking
    # problems, already-sent) used to exit 0 like a successful send, and
    # review_gate reads that exit code: an approved bulletin that the sender
    # declined to mail got a ":white_check_mark: Sent — approved by …" reply in
    # the review thread and nobody knew it had not gone. A dry run still exits 0
    # — it is the documented default, not a failure.
    def _rc(res):
        wanted = a.send or a.preview
        return 1 if wanted and not (res or {}).get("published") else 0

    if a.rcs_ncs:
        res = send_rcs_ncs(do_send=a.send, preview=a.preview, test=a.test,
                           force=a.force, notify=a.notify, out_dir=a.out_dir)
        # Already out this week is DONE, not a failure. review_gate retries the
        # companion on every pass after the DD send (f6f68a7), so this branch is
        # hit hourly once it has gone; as exit 1 it opened "RCs and NCs failed"
        # at 19:00 Thu 2026-11-05 and repeated to 22:00, an hour after the email
        # went out at 18:00. A hard block still exits 1.
        if (res or {}).get("reason") == "already sent":
            return 0
        return _rc(res)
    if a.dd:
        return _rc(send_dd(do_send=a.send, preview=a.preview, test=a.test,
                           force=a.force, notify=a.notify, out_dir=a.out_dir,
                           credico=False if a.no_credico else "auto"))
    return _rc(send(tab=a.tab, do_send=a.send, preview=a.preview, test=a.test,
                    force=a.force, out_dir=a.out_dir))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
