"""The new-script interviewer's day PDF, also as a reply to the New Script
Tracker's 7 PM post in #new-1st-round-script-test (Megan, 2026-12-14: "I want
her score card sent with this post in the channel - in a reply to this thread").

The scorecards post after 6 PM and the tracker posts at 7 PM, so the PDF goes
in on the first scorecard tick that finds the tracker's post (every 30 min
until midnight). It is the same PDF as in #ars-recruiting-numbers, scores and
all. Once per person per day; when a later tick adds interviews to her day, the
reply's PDF is swapped for the whole day's (the old file is deleted).
Nothing here ever holds the scorecards: every failure is printed and retried
on the next tick.
"""
import datetime as dt
from typing import Dict, Optional

from automations.first_round_scorecards import day_pdf, fathom

LIVE = True
CHANNEL = "C0CRMQBANCC"              # #new-1st-round-script-test (the tracker's send_to)
LUCY_USER_ID = "U0BCG8F9B5Z"          # the tracker posts as Lucy Reporting


def _people():
    from automations.new_script_tracker import run as tracker
    return [p for p in tracker.load_config() if CHANNEL in (p.get("send_to") or [])]


def tracker_title(full_name: str, day: dt.date) -> str:
    """The tracker's first line, as new_script_tracker.run.message writes it."""
    from automations.new_script_tracker import run as tracker
    return f"{full_name} · New 1st Round Script* — {tracker.day_label(day)}"


def find_post(client, full_name: str, day: dt.date) -> str:
    """The ts of Lucy's tracker post for `day`, or ""."""
    start = dt.datetime.combine(day, dt.time(0), fathom.CT).timestamp()
    want = tracker_title(full_name, day)
    resp = client.conversations_history(channel=CHANNEL, oldest=str(start),
                                        latest=str(start + 86400), limit=200)
    for m in resp.get("messages") or []:
        if m.get("user") == LUCY_USER_ID and want in (m.get("text") or ""):
            return m["ts"]
    return ""


def attach(client, day: dt.date, *, ledger=None, save=None, rows_for=None) -> int:
    """Reply each tracked person's day PDF under her tracker post. Returns how
    many were posted. A day with no PDF for her costs no Slack call."""
    if not LIVE:
        return 0
    from automations.first_round_scorecards import run
    ledger = ledger or run._ledger
    save = save or run._save
    rows_for = rows_for or (lambda name: sorted(
        run._day_rows(day, name, [], keep=False),
        key=lambda r: r[0].get("recording_start_time") or ""))
    posted = 0
    for person in _people():
        first = person["name"].split()[0]
        key = f"{day.isoformat()}|{first}"
        data = ledger()
        pdf = (data.get("_day_pdf") or {}).get(key)
        if not pdf:
            continue                                  # no scorecard for her today
        was: Optional[Dict] = (data.get("_tracker_pdf") or {}).get(key)
        if was and set(pdf.get("ids") or ()) <= set(was.get("ids") or ()):
            continue                                  # already in the thread
        try:
            ts = find_post(client, person["name"], day)
        except Exception as exc:  # noqa: BLE001
            print(f"  tracker thread: {first} - can't read {CHANNEL} ({type(exc).__name__}: {exc})")
            continue
        if not ts:
            print(f"  tracker thread: {first} - no 7 PM post yet, next tick")
            continue
        rows = rows_for(first)
        path = day_pdf.make(first, day, rows) if rows else None
        if not path:
            print(f"  tracker thread: {first} - no saved grades on this machine")
            continue
        try:
            resp = client.files_upload_v2(
                channel=CHANNEL, thread_ts=ts, file=str(path), filename=path.name,
                title=f"{first} · 1st Round Scorecard · {day:%b} {day.day}",
                initial_comment=run.pdf_comment(day))
        except Exception as exc:  # noqa: BLE001
            print(f"  tracker thread: {first} - upload FAILED {type(exc).__name__}: {exc}")
            continue
        if not resp.get("ok"):
            print(f"  tracker thread: {first} - upload FAILED")
            continue
        from automations.shared import slack_metrics_post as smp
        file_id = smp._uploaded_file_id(resp)
        if was and was.get("file") and was.get("file") != file_id:
            try:                  # never two of her PDFs to pick between
                client.files_delete(file=was["file"])
            except Exception as exc:  # noqa: BLE001
                print(f"  tracker thread: {first} - old PDF not deleted ({type(exc).__name__})")
        data = ledger()
        data.setdefault("_tracker_pdf", {})[key] = {
            "file": file_id, "ts": ts, "ids": sorted(str(m.get("recording_id")) for m, _, _ in rows)}
        save(data)
        print(f"  tracker thread: {first}'s day PDF posted")
        posted += 1
    return posted


def run_tick(day: dt.date) -> None:
    """The scorecard tick's hook: never raises."""
    if not LIVE:
        return
    try:
        from automations.first_round_scorecards import run
        data = run._ledger()
        keys = {f"{day.isoformat()}|{p['name'].split()[0]}" for p in _people()}
        if not keys & set(data.get("_day_pdf") or {}):
            return                                    # nothing of hers today: no Slack
        from automations.shared import slack_metrics_post as smp
        attach(smp._client(), day)
    except Exception as exc:  # noqa: BLE001
        print(f"TRACKER THREAD FAILED {type(exc).__name__}: {exc}")
