"""Saturday Slack send of Raf's Daily Expenses (Maud 2026-12-08: "send on slack to Raf and I every
Saturday at 10:30am").

Refreshes the tab first (full run, newest week unfolded), then renders the weekly table for the
newest week -- Category | WE total | Monday..Sunday -- to a PNG (exact-sheet render via the Sheets
PDF export, no browser) and sends it as ONE group DM from Lucy to Raf + Maud, with the week total,
how many rows are still Unsorted, and a link to the tab.

Saturday 10:30 means Tiller has synced through Friday (its daily sync lands ~12-4 PM CT), so the
picture is Monday..Friday of the current week; Saturday/Sunday fill in on the next run.

FOR RAF TO REVIEW (Maud 2026-12-08): things Maud needs Raf to look at, collected through the week
in the 'For Raf to Review' tab of Raf's PNL (Added | What to review | Sent). Every row with an empty
'Sent' goes in the DM as a bullet list; after a real send (not an --only test) the rows get the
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
import sys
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
    """Render the newest week of the weekly table. Returns (png, caption)."""
    from automations.org_sales_board.screenshot_email import _export_png, _access_token
    sh = R._client().open_by_key(R.RAF)
    ws = sh.worksheet(R.TAB)
    m = ws.get(f"{R.col(R.BOX)}1:{R.col(R.BOX + 1)}20", value_render_option="UNFORMATTED_VALUE")
    nrows = next(i for i, r in enumerate(m, start=1) if r and str(r[0]).strip() == "Total")
    we, total = str(m[0][1]), m[nrows - 1][1]
    cats = ws.get("E2:E5000", value_render_option="UNFORMATTED_VALUE")
    uns = sum(1 for r in cats if r and str(r[0]).strip() == R.UNS)
    rng = f"{R.col(R.BOX)}1:{R.col(R.BOX + 8)}{nrows}"
    out.parent.mkdir(parents=True, exist_ok=True)
    _export_png(GID, rng, out, _access_token(), spreadsheet_id=R.RAF)
    lines = [f"*Raf Daily Expenses: {we}*",
             f"Week total so far: *{_money(total)}*"]
    if uns:
        lines.append(f"{uns} row(s) still Unsorted: please pick a category on the tab")
    items = open_items(review_ws(sh))
    if items:
        lines.append("\n*For Raf to review:*")
        lines += [f"• {t}" for _r, t in items]
    lines.append(f"<{LINK}|Open the Daily Expenses tab>")
    return out, "\n".join(lines), items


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
    png, text, items = build(OUT_DIR / "raf_daily_expenses_week.png")
    print(f"picture: {png} ({png.stat().st_size // 1024} KB)\n{text}")
    from automations.shared import slack_metrics_post as smp
    users = [u.strip() for u in a.only.split(",") if u.strip()] or RECIPIENTS
    if a.post:
        from automations.icd_alerts import post as P
        P._require_lucy()                                   # goes out as Lucy or not at all
    resp = smp.dm_users_with_file(png, users=users, comment=text, file_name="Raf Daily Expenses.png",
                                  dry_run=not a.post, as_bot=False)
    print(f"result: {resp}")
    if not a.post:
        return 0
    failed = [r.get("user_id") for r in resp.get("results", []) if not r.get("ok")]
    if not resp.get("ok") or failed:
        print(f"SEND FAILED{f' for {failed}' if failed else ''}")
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
