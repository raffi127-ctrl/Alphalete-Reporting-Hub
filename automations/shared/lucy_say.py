"""Say something in Slack AS LUCY, from a Lucy, by hand.

    lucy rerun lucy_say --users U04G5HJBGFN,U088E2KJEV8 --text "short note"
    lucy rerun lucy_say --channel C07J46MQNUX --text-b64 <base64 of the text>

NO `--` BEFORE THE FLAGS: the queue hands it straight to argparse, which then
reads everything after it as positionals (first run, 2026-12-02 14:49). A
stray one is dropped here anyway.

WHY: a message about the Hub's own work should come from Lucy, not from
whoever's laptop ran the command (Carlos 2026-12-02: "the slack message
should come from you not me"). Only a Lucy holds Lucy's token, and the only
way to run code on a Lucy by hand is the control queue -- so this is the
queue-shaped way to post one message. Group DM (several --users) or one
channel; text inline, or base64 so line breaks and quotes survive the Sheet
round-trip untouched. --file attaches a file out of the repo (Megan 2026-12-02:
"I need the full script ... not just partial").

AS LUCY OR NOT AT ALL: assert_posting_as_lucy runs first, so a laptop with a
person's token in the Lucy slot posts nothing.

Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import argparse
import base64
import sys
from typing import List, Optional


def _text(a) -> str:
    if a.text_b64:
        return base64.b64decode(a.text_b64.encode("ascii")).decode("utf-8")
    return a.text or ""


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", default="", help="Slack user ids, comma-separated: one group DM")
    ap.add_argument("--channel", default="", help="a channel or DM id instead of --users")
    ap.add_argument("--text", default="")
    ap.add_argument("--text-b64", default="", help="the text, base64 (line breaks survive the queue)")
    ap.add_argument("--file", default="", help="a file to attach, path relative to the repo (e.g. resources/icd-alerts-relay.gs)")
    ap.add_argument("--dry-run", action="store_true")
    argv = [x for x in (sys.argv[1:] if argv is None else list(argv)) if x != "--"]
    a = ap.parse_args(argv)
    text = _text(a).strip()
    users = [u.strip() for u in a.users.split(",") if u.strip()]
    if not text or not (users or a.channel):
        print("✗ need --text/--text-b64 and --users or --channel")
        return 2
    path = None
    if a.file:
        from pathlib import Path
        path = Path(__file__).resolve().parents[2] / a.file
        if not path.is_file():
            print("✗ no such file in the repo: %s" % a.file)
            return 2
    print("to: %s%s\n---\n%s\n---" % (a.channel or ", ".join(users), (" + file %s" % path.name) if path else "", text))
    if a.dry_run:
        print("DRY RUN -- nothing sent")
        return 0
    from automations.icd_alerts.post import assert_posting_as_lucy
    from automations.shared import slack_metrics_post as smp
    assert_posting_as_lucy(log=print)
    client = smp._client()
    channel = a.channel or client.conversations_open(users=",".join(users))["channel"]["id"]
    if path:
        r = client.files_upload_v2(channel=channel, file=str(path), filename=path.name, initial_comment=text)
        print("✓ sent %s as Lucy to %s" % (path.name, channel))
        return 0
    r = client.chat_postMessage(channel=channel, text=text, unfurl_links=False, unfurl_media=False)
    print("✓ sent as Lucy to %s (ts %s)" % (channel, r.get("ts")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
