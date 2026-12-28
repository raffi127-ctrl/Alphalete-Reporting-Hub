"""Saturday Slack send of Raf's Daily Expenses (Maud 2026-12-08: "send on slack to Raf and I every
Saturday at 10:30am").

Refreshes the tab first (full run, newest week unfolded), then renders the weekly table for the
newest week -- Category | WE total | Monday..Sunday -- to a PNG (exact-sheet render via the Sheets
PDF export, no browser) and sends ONE group DM from Lucy to Raf + Maud. The message itself is only the
title + week total (Maud 2026-12-11); its THREAD holds the review list, how many rows are still
Unsorted, the link to the tab, and then the picture.

Saturday 10:30 means Tiller has synced through Friday (its daily sync lands ~12-4 PM CT), so the
picture is Monday..Friday of the current week; Saturday/Sunday fill in on the next run.

FOR RAF TO REVIEW (Maud 2026-12-08): things Maud needs Raf to look at, collected through the week
in the 'For Raf to Review' tab of Raf's PNL (Added | What to review | Sent). Every row with an empty
'Sent' goes in the DM's thread as a bullet list; after a real send (not an --only test) the rows get the
send date in 'Sent', so next week only lists new ones. Clear a 'Sent' cell to list it again.
    python -m automations.raf_daily_expenses.slack_send --add "text"     # add one
    python -m automations.raf_daily_expenses.slack_send --list           # show the open ones

Only sends once per Saturday: a marker file in output/raf_daily_expenses/ stops a second send.

    python -m automations.raf_daily_expenses.slack_send            # dry-run: builds the PNG only
    python -m automations.raf_daily_expenses.slack_send --post     # sends
    python -m automations.raf_daily_expenses.slack_send --post --only U045USN7NCD   # test to one person
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import sys
import time
from pathlib import Path

from automations.raf_daily_expenses import run as R

RECIPIENTS = [
    "U045Z8N0ZQC",   # Rafael Hidalgo
    "U045USN7NCD",   # Maud Miller
]
GID = 1499170572     # 'Daily Expenses' tab
OUT_DIR = Path(__file__).resolve().parents[2] / "output" / "raf_daily_expenses"
REVIEW_TAB = "For Raf to Review"
REVIEW_HEAD = ["Added", "What to review", "Sent"]
LINK = f"https://docs.google.com/spreadsheets/d/{R.RAF}/edit#gid={GID}"

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def _money(v) -> str:
    try:
        return f"${float(v):,.2f}"
    except (TypeError, ValueError):
        return str(v)


def review_ws(sh):
    """The 'For Raf to Review' tab, made on first use."""
    try:
        return sh.worksheet(REVIEW_TAB)
    except Exception:
        ws = sh.add_worksheet(REVIEW_TAB, rows=200, cols=3)
        ws.update(range_name="A1", values=[REVIEW_HEAD])
        sh.batch_update({"requests": [
            {"repeatCell": {"range": {"sheetId": ws.id, "startRowIndex": 0, "endRowIndex": 1},
                            "cell": {"userEnteredFormat": {"backgroundColor": {"red": .13, "green": .23, "blue": .38},
                                                           "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}}}},
                            "fields": "userEnteredFormat(backgroundColor,textFormat)"}},
            {"updateSheetProperties": {"properties": {"sheetId": ws.id, "gridProperties": {"frozenRowCount": 1}},
                                       "fields": "gridProperties.frozenRowCount"}}] + [
            {"updateDimensionProperties": {"range": {"sheetId": ws.id, "dimension": "COLUMNS", "startIndex": i, "endIndex": i + 1},
                                           "properties": {"pixelSize": px}, "fields": "pixelSize"}}
            for i, px in enumerate((90, 600, 90))]})
        return ws


def open_items(ws):
    """[(sheet row, text)] still to send."""
    v = ws.get("A2:C500")
    return [(i, r[1].strip()) for i, r in enumerate(v, start=2)
            if len(r) > 1 and r[1].strip() and not (len(r) > 2 and r[2].strip())]


def build(out: Path):
    """Render the newest week of the weekly table. Returns (png, message, thread text, review items)."""
    from automations.org_sales_board.screenshot_email import _export_png, _access_token
    sh = R._client().open_by_key(R.RAF)
    ws = sh.worksheet(R.TAB)
    m = ws.get(f"{R.col(R.BOX)}1:{R.col(R.BOX + 1)}60", value_render_option="UNFORMATTED_VALUE")
    tr = next(i for i, r in enumerate(m, start=1) if r and str(r[0]).strip() == "Total")
    nrows = max(i for i, r in enumerate(m, start=1) if r and str(r[0]).strip())   # Payroll etc. sit under the Total
    we, total = str(m[0][1]), m[tr - 1][1]
    cats = ws.get("E2:E5000", value_render_option="UNFORMATTED_VALUE")
    uns = sum(1 for r in cats if r and str(r[0]).strip() == R.UNS)
    rng = f"{R.col(R.BOX)}1:{R.col(R.BOX + 8)}{nrows}"
    out.parent.mkdir(parents=True, exist_ok=True)
    _export_png(GID, rng, out, _access_token(), spreadsheet_id=R.RAF)
    head = f"*Raf Daily Expenses: {we}*\nWeek total so far: *{_money(total)}*"
    items = open_items(review_ws(sh))
    lines = []
    if items:
        lines.append("*For Raf to review:*")
        lines += [f"• {html.escape(t, quote=False)}" for _r, t in items] + [""]
    if uns:
        lines.append(f"{uns} row(s) still Unsorted: please pick a category on the tab")
    lines.append(f"<{LINK}|Open the Daily Expenses tab>")
    return out, head, "\n".join(lines), items


def _tries(fn, n=3):
    """A thread reply that fails is tried again, so the message isn't left without its details."""
    for i in range(n):
        try:
            return fn()
        except Exception as e:
            if i == n - 1:
                raise
            print(f"  retry after {type(e).__name__}: {str(e)[:100]}")
            time.sleep(5)


def send(users, head: str, thread: str, png: Path) -> None:
    """One (group) DM, then its thread: the details, then the picture. Raises if any part fails."""
    from automations.icd_alerts import post as P
    from automations.shared import slack_metrics_post as smp
    P._require_lucy()                                       # goes out as Lucy or not at all
    client = smp._client()
    ch = client.conversations_open(users=",".join(users))["channel"]["id"]
    ts = client.chat_postMessage(channel=ch, text=head)["ts"]
    _tries(lambda: client.chat_postMessage(channel=ch, thread_ts=ts, text=thread, unfurl_links=False))
    _tries(lambda: client.files_upload_v2(channel=ch, thread_ts=ts, file=str(png), filename="Raf Daily Expenses.png"))
    print(f"sent to {users}: channel {ch}, message {ts}, details + picture in its thread")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--post", action="store_true", help="actually send (default: dry-run)")
    ap.add_argument("--only", default="", help="comma-separated Slack user id(s) instead of Raf + Maud")
    ap.add_argument("--force", action="store_true", help="send even if this week's send already went")
    ap.add_argument("--add", default="", help="add one thing for Raf to review, then stop")
    ap.add_argument("--list", action="store_true", help="show what is still to send for Raf to review")
    ap.add_argument("--no-refresh", action="store_true", help="skip the tab refresh first")
    a = ap.parse_args(argv)
    today = dt.date.today()
    if a.add or a.list:
        ws = review_ws(R._client().open_by_key(R.RAF))
        if a.add:
            ws.append_row([f"{today.month}/{today.day}/{today:%y}", a.add.strip(), ""], value_input_option="USER_ENTERED")
            print(f"added for Raf to review: {a.add.strip()}")
        for _r, t in open_items(ws):
            print(f"  • {t}")
        return 0
    marker = OUT_DIR / f"slack_sent_{today.isoformat()}"
    if a.post and marker.exists() and not a.force and not a.only:
        print(f"already sent today ({marker.name}) — nothing to do")
        return 0
    if not a.no_refresh:
        R.main(["--expand-newest"])
    png, head, thread, items = build(OUT_DIR / "raf_daily_expenses_week.png")
    print(f"picture: {png} ({png.stat().st_size // 1024} KB)\nMESSAGE:\n{head}\nTHREAD:\n{thread}")
    users = [u.strip() for u in a.only.split(",") if u.strip()] or RECIPIENTS
    if not a.post:
        print(f"dry-run: not sent (would go to {users})")
        return 0
    try:
        send(users, head, thread, png)
    except Exception as e:
        print(f"SEND FAILED: {type(e).__name__}: {str(e)[:300]}")
        return 1
    if not a.only:
        if items:
            ws = review_ws(R._client().open_by_key(R.RAF))
            ws.batch_update([{"range": f"C{r}", "values": [[f"{today.month}/{today.day}/{today:%y}"]]} for r, _t in items],
                            value_input_option="USER_ENTERED")
        marker.write_text(dt.datetime.now().isoformat(timespec="minutes"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
