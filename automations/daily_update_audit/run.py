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
    """(the day's rows, rows typed under the days around it)."""
    from automations.recruiting_report.fill import _retry, open_by_key
    sh = _retry(lambda: open_by_key(o.sheet))
    grid = _retry(lambda: sh.worksheet(o.tab).get_values("A1:P"))
    lay = A.resolve(grid[0] if grid else [])
    return A.sheet_rows(grid, lay, day), A.rows_near(grid, lay, day)


def read_appstream(o: C.Office, day: dt.date) -> List[dict]:
    from automations.raf_daily_update import layout as RL
    from automations.raf_daily_update.run import _harvest_with_retry
    return RL.build_rows(_harvest_with_retry(day, o.appstream_id))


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


def post(o: C.Office, text: str, channel: Optional[str] = None) -> None:
    """As this machine's Slack login (Lucy on a Lucy)."""
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    ch = channel or client.conversations_open(users=dm_users(o))["channel"]["id"]
    client.chat_postMessage(channel=ch, text=text)
    log("  posted to %s" % ch)


SENT = OUT_DIR / "sent.json"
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
    typed, nearby = read_sheet(o, day)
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
    findings = A.audit(expected, typed, nearby, o.logs_no_shows)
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
        else:
            log("  nothing new to post (already sent)")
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
    a = ap.parse_args(argv)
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
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
