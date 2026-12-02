"""End-of-day post: every 2nd round scorecard of the day for Cody Cannon's
office, in Cody's recruiting channel (Raf, Slack 2026-11-30 21:42, "LUCY 2nd rd scores": "all the
scorecards for any second-round recordings sent here at the end of the day
... tag Cody ... tag me for the next 2 weeks, and then after 2 weeks, it
stops tagging me").

Each night (com.alphalete.lucy-day-scores on LUCY 1, 9:30 PM CT):

  message  "LUCY 2nd Round Scorecards - <day>" + tags + today's list
  reply    one PDF per owner for today (counted recordings only)

Once a day per channel (ledger in output/state/lucy_day_scores/).
"""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER_DIR = ROOT / "output" / "state" / "lucy_day_scores"
TITLE = "LUCY 2nd Round Scorecards"

# Cody's office channel, 21151-aeon-specialized-consulting-inc-cody-cannon (Eve 12/1).
CHANNEL = "C0ATYN2L73R"
OWNER = "Cody Cannon"                            # only this office's recordings
# (slack id, last day tagged or None = always)
TAGS = [
    ("U06JC024Y2U", None),                       # Cody Cannon
    ("U045Z8N0ZQC", dt.date(2026, 12, 14)),      # Rafael Hidalgo - 2 weeks from 12/1
]
FILES_PER_UPLOAD = 10                            # files_upload_v2 cap
PAUSE_S = 1.2


def tags_for(day: dt.date) -> str:
    return " ".join("<@%s>" % uid for uid, until in TAGS if until is None or day <= until)


def is_owner(name: str, owner: str = "") -> bool:
    from automations.lucy_recordings_sheet import owner_threads as ot
    want = ot._words(owner or OWNER)
    return bool(want) and want <= ot._words(name or "")


def plan_day(kept: list, export: dict, guesses: dict, day: dt.date) -> dict:
    """owner -> {day iso: [record, ...]} for counted recordings on `day` only,
    OWNER's office only (same shape owner_threads.build_pdfs takes)."""
    from automations.lucy_recordings_sheet import owner_threads as ot
    iso = day.isoformat()
    full = ot.plan(kept, export, guesses, day)
    return {o: {iso: v[iso]} for o, v in full.items() if v.get(iso) and is_owner(o)}


def message(day: dt.date, rows: list) -> str:
    from automations.lucy_recordings_sheet.run import yesterday_text
    body = yesterday_text(day.isoformat(), rows, office=OWNER).split("\n", 1)
    label = "%s, %s %d" % (day.strftime("%A"), day.strftime("%b"), day.day)
    head = "*%s — %s*" % (TITLE, label)
    tags = tags_for(day)
    rest = body[1] if len(body) > 1 else ""
    return "\n".join(x for x in (head, tags, rest) if x)


def _ledger(day: dt.date) -> tuple:
    path = LEDGER_DIR / ("%s.json" % day.isoformat())
    try:
        return path, json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return path, {}


def post(client, channel: str, day: dt.date, rows: list, pdfs: dict, log=print) -> str:
    """Posts the day; returns the message ts ('' if skipped). pdfs =
    (owner, day iso) -> (path, n) from owner_threads.build_pdfs."""
    path, ledger = _ledger(day)
    if channel in ledger:
        log("[day scores] already posted %s in %s (ts %s) - skipped"
            % (day, channel, ledger[channel]))
        return ""
    if channel.startswith("U"):                  # a person = test DM
        channel = client.conversations_open(users=channel)["channel"]["id"]
    ts = client.chat_postMessage(channel=channel, text=message(day, rows),
                                 unfurl_links=False)["ts"]
    files = sorted(pdfs.items())
    for i in range(0, len(files), FILES_PER_UPLOAD):
        time.sleep(PAUSE_S)
        chunk = files[i:i + FILES_PER_UPLOAD]
        kw = {"initial_comment": "Today's scorecards:"} if i == 0 else {}
        client.files_upload_v2(
            channel=channel, thread_ts=ts,
            file_uploads=[{"file": str(p), "filename": Path(p).name,
                           "title": "%s · %d scorecard%s" % (owner, n, "" if n == 1 else "s")}
                          for (owner, _d), (p, n) in chunk], **kw)
    ledger[channel] = ts
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ledger, indent=1), encoding="utf-8")
    log("[day scores] %s -> %s ts=%s (%d PDF(s))" % (day, channel, ts, len(files)))
    return ts
