"""Daily Update auditor — run it (READ-ONLY: never writes the owner's sheet).

For each office in config.OFFICES: read the day's rows on the owner's Daily
Update tab, pull the same day's 2nd rounds from ApplicantStream
(raf_daily_update.run.harvest), and list what doesn't match. Default day =
YESTERDAY in the office's time zone: the run is meant for the night (Raf
2026-12-09: "We can have it do it during the night"), when the admin has
finished the sheet and the BOB calls are on the AppStream calendar.

The report prints and is saved to output/daily_update_audit/. With --post
it goes to the owner + the office's admin in a group DM; an office with no
admin on file goes to the owner + Eve (Eve 2026-12-10). A clean day posts nothing.
Tests: --post-to D087ZGE2B0F (Eve's self-DM) — never anyone else.

    python -m automations.daily_update_audit.run                 # all, yesterday
    python -m automations.daily_update_audit.run --office vincent --date 2026-12-08
    python -m automations.daily_update_audit.run --sheet-only    # no AppStream
    python -m automations.daily_update_audit.run --post          # nightly
    python -m automations.daily_update_audit.run --post-to D087ZGE2B0F  # test
    python -m automations.daily_update_audit.run --followups-only --post-to D087ZGE2B0F

After the alerts, the nightly --post pass also does the follow-ups
(followups.py, Eve 2026-12-16): replies in the office group DMs and a
re-audit 2 days after each alert, both to EVE ONLY.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import List, Optional
from zoneinfo import ZoneInfo

from automations.daily_update_audit import audit as A
from automations.daily_update_audit import config as C
from automations.daily_update_audit import followups as F

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "output" / "daily_update_audit"


def log(msg: str) -> None:
    print("[%s] %s" % (dt.datetime.now().replace(microsecond=0).isoformat(),
                       msg), flush=True)


def read_sheet(o: C.Office, day: dt.date):
    """(the day's rows, rows typed under the days around it, rows with no
    date)."""
    from automations.recruiting_report.fill import _retry, open_by_key
    sh = _retry(lambda: open_by_key(o.sheet))
    grid = _retry(lambda: sh.worksheet(o.tab).get_values("A1:P"))
    lay = A.resolve(grid[0] if grid else [])
    return (A.sheet_rows(grid, lay, day), A.rows_near(grid, lay, day),
            A.rows_undated(grid, lay))


def read_appstream(o: C.Office, day: dt.date) -> List[dict]:
    from automations.raf_daily_update import layout as RL
    from automations.raf_daily_update.run import _harvest_with_retry
    return RL.build_rows(_harvest_with_retry(day, o.appstream_id))


RESCHEDULE_DAYS = 7


def read_later_rosters(o: C.Office, day: dt.date) -> List[dict]:
    """Everyone on the 2nd-round rosters of the RESCHEDULE_DAYS after `day`."""
    from automations.applicant_tracker.applicantstream import session
    from automations.applicant_tracker.run import (
        L_2ND_ROSTER, N_2R_COLS, date_header_for)
    from automations.daily_update_fill.run import ensure_week, pick_sunday
    weeks = {}  # type: dict
    for n in range(1, RESCHEDULE_DAYS + 1):
        d = day + dt.timedelta(days=n)
        weeks.setdefault(pick_sunday(d), []).append(d)
    out = []
    with session() as app:
        app.select_office(o.appstream_id)
        for sun, days in sorted(weeks.items()):
            app.open_retention_details()
            if not ensure_week(app, sun):
                log("  !! week of %s would not open: reschedules into it are "
                    "not checked" % sun)
                continue
            hrefs = [app.detail_href(L_2ND_ROSTER, date_header_for(d))
                     for d in days]
            for href in [h for h in hrefs if h]:
                for r in app.scrape_at(href, N_2R_COLS):
                    r = [str(x) for x in r] + [""] * 4
                    out.append({"first": r[0], "last": r[1], "phone": r[3]})
    return out


def find_mistakes(o: C.Office, day: dt.date, expected: List[dict],
                  typed: List[dict], nearby: List[dict],
                  undated: Optional[List[dict]] = None) -> List[A.Finding]:
    """audit(), minus no-shows AppStream moved to a later day. The later days
    are only read when somebody needs it."""
    findings = A.audit(expected, typed, nearby, o.logs_no_shows, undated)
    if not A.unmatched_no_shows(findings, typed):
        return findings
    try:
        later = read_later_rosters(o, day)
    except Exception as e:  # noqa: BLE001 - keep the finding, never lose the run
        log("  !! reschedule check failed: %s: %s" % (type(e).__name__, e))
        return findings
    kept = A.drop_rescheduled(findings, typed, later)
    for f in findings:
        if f not in kept:
            log("  %s: no-show, rescheduled to a later day -> not a mistake"
                % f.name)
    return kept


def dm_users(o: C.Office) -> str:
    """Who gets the DM, comma-joined for conversations.open.

    Eve 2026-12-10: owner + admin on file -> just the two of them. No admin
    yet -> owner + Eve, so Eve can help the owner until there is one."""
    owner = (o.owner_slack,) if o.owner_slack else ()
    if owner and o.admins:
        who = owner + tuple(o.admins)
    else:
        who = owner + tuple(o.admins) + (C.EVE,)
    return ",".join(dict.fromkeys(who))


def _slack():
    from automations.shared import slack_metrics_post as smp
    return smp._client()


def post(o: C.Office, text: str, channel: Optional[str] = None) -> None:
    """As this machine's Slack login (Lucy on a Lucy)."""
    client = _slack()
    ch = channel or client.conversations_open(users=dm_users(o))["channel"]["id"]
    client.chat_postMessage(channel=ch, text=text)
    log("  posted to %s" % ch)


SENT = OUT_DIR / "sent.json"
PENDING = OUT_DIR / "pending.json"          # alerts waiting for the recheck
SEEN = OUT_DIR / "replies_seen.json"        # replies already sent to Eve
REPEAT_DAYS = 7


def _key(o: C.Office, f: A.Finding) -> str:
    return "%s|%s|%s" % (o.key, f.kind, " ".join(f.name.lower().split()))


def not_sent_yet(o: C.Office, findings: List[A.Finding], today: dt.date,
                 sent: dict) -> List[A.Finding]:
    """Drop what the admin already got in the last REPEAT_DAYS nights: a
    person interviewed one day and BOB'd the next shows up on both nights
    (Matthew Delay, Drew 12/8 + 12/9)."""
    out = []
    for f in findings:
        when = sent.get(_key(o, f))
        if when and (today - dt.date.fromisoformat(when)).days < REPEAT_DAYS:
            continue
        out.append(f)
    return out


def _load_sent() -> dict:
    try:
        return json.loads(SENT.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def run_office(o: C.Office, day: Optional[dt.date], sheet_only: bool,
               do_post: bool = False, post_to: Optional[str] = None) -> str:
    day = day or (dt.datetime.now(ZoneInfo(o.tz)).date() - dt.timedelta(days=1))
    log("%s (%s): AppStream %s, day %s" % (o.owner, o.key, o.appstream_id, day))
    typed, nearby, undated = read_sheet(o, day)
    log("  sheet: %d rows for %s" % (len(typed), day))
    if sheet_only:
        return "\n".join("  row %s: %s %s | %s | BOB %s" % (
            r["_row"], r["first"], r["last"], r["status"],
            r.get("bob_date", "")) for r in typed)
    if not typed and not nearby:
        # Eve 2026-12-10: Hasan / Algemar / Salik have the tab but never used
        # it. Stay on for them: a tab with nothing within 7 days of the day
        # is "not in use yet" -> no AppStream pull, no message. The first
        # week they type in it, the check starts by itself.
        msg = "%s: Daily Update not in use yet (nothing typed near %s/%s)" % (
            o.owner, day.month, day.day)
        log("  " + msg)
        return msg
    expected = read_appstream(o, day)
    findings = find_mistakes(o, day, expected, typed, nearby, undated)
    text = A.report(o.owner, day, len(expected), len(typed), findings)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / ("%s-%s.txt" % (day.isoformat(), o.key))
    path.write_text(text + "\n", encoding="utf-8")
    log("  saved %s" % path)
    if post_to and findings:           # test: no memory touched
        post(o, text, post_to)
    elif do_post and findings:
        today = dt.date.today()
        sent = _load_sent()
        new = not_sent_yet(o, findings, today, sent)
        if new:
            post(o, A.report(o.owner, day, len(expected), len(typed), new))
            for f in new:
                sent[_key(o, f)] = today.isoformat()
            SENT.write_text(json.dumps(sent, indent=1), encoding="utf-8")
            pending = _load_pending(today)
            F.add_pending(pending, o.key, day, [f.name for f in new], today)
            F.save_json(PENDING, pending)
        else:
            log("  nothing new to post (already sent)")
    return text


def _load_pending(today: dt.date) -> List[dict]:
    """pending.json; on the very first run, seeded from sent.json so alerts
    sent before the follow-ups existed get rechecked."""
    if PENDING.exists():
        return F.load_json(PENDING, [])
    return F.seed_from_sent(_load_sent(), today)


def _user_names(client, ids) -> dict:
    out = {}
    for uid in set(ids):
        try:
            u = client.users_info(user=uid)["user"]
            out[uid] = (u.get("real_name") or u.get("profile", {}).get(
                "real_name") or u.get("name") or uid)
        except Exception:  # noqa: BLE001
            out[uid] = uid
    return out


def run_followups(today: Optional[dt.date] = None,
                  send_to: Optional[str] = None) -> str:
    """Replies + 2-day rechecks -> one DM to Eve. send_to = test channel:
    the message goes there and no state is saved (nothing is used up)."""
    today = today or dt.date.today()
    client = _slack()
    blocks: List[List[str]] = []

    # 1. replies in the group DMs of offices alerted in the last 10 days
    sent = _load_sent()
    seen = F.load_json(SEEN, [])
    new_seen = []
    alerted = {k.split("|", 1)[0] for k, when in sent.items()
               if (today - dt.date.fromisoformat(when)).days
               <= F.REPLY_WINDOW_DAYS}
    if alerted:
        bot_user = client.auth_test()["user_id"]
        oldest = (dt.datetime.now() - dt.timedelta(
            days=F.REPLY_WINDOW_DAYS)).timestamp()
        for key in sorted(alerted):
            o = C.office(key)
            if not o:
                continue
            try:
                ch = client.conversations_open(
                    users=dm_users(o))["channel"]["id"]
                got = [m for m in F.human_replies(
                    F.read_group(client, ch, oldest), bot_user, seen)
                    if m.get("user") != C.EVE]   # Eve's own words: she knows
            except Exception as e:  # noqa: BLE001
                log("  !! replies %s: %s: %s" % (key, type(e).__name__, e))
                continue
            log("  replies %s: %d new" % (key, len(got)))
            if got:
                names = _user_names(client, [m["user"] for m in got])
                blocks.append(F.reply_lines(o.owner, got, names))
                new_seen += [m["ts"] for m in got]

    # 2. re-audit what was flagged 2 days ago
    pending = _load_pending(today)
    keep = [p for p in pending if p not in F.due(pending, today)]
    for p in F.due(pending, today):
        o = C.office(p["office"])
        if not o:
            continue
        day = dt.date.fromisoformat(p["day"])
        try:
            typed, nearby, undated = read_sheet(o, day)
            findings = find_mistakes(o, day, read_appstream(o, day), typed,
                                     nearby, undated)
        except Exception as e:  # noqa: BLE001 — try again tomorrow, max 5 days
            log("  !! recheck %s %s: %s: %s" % (o.key, day,
                                                type(e).__name__, e))
            if (today - dt.date.fromisoformat(p["posted_on"])).days < 5:
                keep.append(p)
            continue
        wrong = F.still_wrong(p["names"], findings)
        log("  recheck %s %s: %d of %d still wrong" % (
            o.key, day, len(wrong), len(p["names"])))
        blocks.append(F.recheck_lines(o.owner, day, p["names"], wrong))

    text = F.eve_message(blocks)
    if text:
        ch = send_to or client.conversations_open(users=C.EVE)["channel"]["id"]
        client.chat_postMessage(channel=ch, text=text)
        log("  follow-up posted to %s" % ch)
    else:
        log("  follow-ups: nothing to tell Eve")
    if not send_to:
        F.save_json(PENDING, keep)
        F.save_json(SEEN, (seen + new_seen)[-500:])
    return text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--office", default="all",
                    help="office key (%s) or 'all'" % ", ".join(C.OFFICES))
    ap.add_argument("--date", help="interview day YYYY-MM-DD "
                    "(default: yesterday, office time)")
    ap.add_argument("--sheet-only", action="store_true",
                    help="only show what the sheet has (no AppStream)")
    ap.add_argument("--post", action="store_true",
                    help="DM the office admin + Eve when something needs fixing")
    ap.add_argument("--post-to", help="send to this one channel instead "
                    "(tests: D087ZGE2B0F, Eve's self-DM)")
    ap.add_argument("--followups-only", action="store_true",
                    help="only the follow-ups (replies + 2-day rechecks)")
    a = ap.parse_args(argv)
    if a.followups_only:
        print(run_followups(send_to=a.post_to), flush=True)
        return 0
    day = dt.date.fromisoformat(a.date) if a.date else None
    keys = list(C.OFFICES) if a.office == "all" else [a.office]
    failed = 0
    for k in keys:
        o = C.office(k)
        if not o:
            log("unknown office %r" % k)
            return 2
        try:
            print(run_office(o, day, a.sheet_only, a.post, a.post_to),
                  flush=True)
        except Exception as e:  # noqa: BLE001 — one office never stops the rest
            failed += 1
            log("  !! %s failed: %s: %s" % (o.key, type(e).__name__, e))
    if a.post and a.office == "all" and not a.date:
        try:
            log("follow-ups (replies + 2-day rechecks, to Eve only)")
            print(run_followups(), flush=True)
        except Exception as e:  # noqa: BLE001
            failed += 1
            log("  !! follow-ups failed: %s: %s" % (type(e).__name__, e))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
