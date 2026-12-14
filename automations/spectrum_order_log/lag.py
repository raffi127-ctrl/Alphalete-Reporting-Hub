"""How many days behind Charter's tracker runs, and a DM to Eve when it stalls.

Eve 2026-12-14: unlike the other programs, Charter (Tableau 'Charter D2D Sales
Metrics') has no fixed delay -- 12/09 it had sales through 12/02, 12/13 through
12/10 -- so nobody could tell a late load from a broken one.

Every morning the Spectrum Order Log (`--post`) hands its lines here:
  * one row per day in the bridge sheet's 'spectrum_lag' tab: the last sale
    date Charter has loaded and how many days behind that is. A few weeks of it
    says what a normal delay looks like;
  * more than MAX_DAYS behind (the worst seen so far) -> one DM to Eve, once
    per stuck date, not every morning.
Never fails the order log.

    python -m automations.spectrum_order_log.lag     # print only: no DM, no write
"""
from __future__ import annotations

import datetime as dt
from typing import List, Optional

MAX_DAYS = 7
# OFF 2026-12-14: Raf knows it is broken and is on it with them, and the boards
# read his Sales Board meanwhile. The daily log stays: it shows when it is fixed.
ALERT = False
TAB = "spectrum_lag"                       # in the bridge sheet
HEADER = ["Checked", "Last Sale Date", "Days Behind", "Lines", "Alerted"]
EVE_SLACK_ID = "U088E2KJEV8"               # resources/owner-slack-ids.md


def last_sale(recs: List[dict]) -> Optional[dt.date]:
    from automations.ov_sales_board.spectrum import to_iso
    days = [d for d in (to_iso(r.get("Sale Date")) for r in recs) if d]
    return dt.date.fromisoformat(max(days)) if days else None


def already_alerted(values: List[list], through: dt.date) -> bool:
    """Was Eve already told about THIS stuck date?"""
    if not values or "Alerted" not in values[0] or "Last Sale Date" not in values[0]:
        return False
    a, s = values[0].index("Alerted"), values[0].index("Last Sale Date")
    return any(len(r) > max(a, s) and r[a].strip() and r[s] == through.isoformat()
               for r in values[1:])


def message(through: dt.date, behind: int) -> str:
    return (f"⚠️ *Spectrum:* Charter no carga ventas nuevas desde el "
            f"{through.month}/{through.day} ({behind} días). Lo normal hasta ahora "
            f"fue {MAX_DAYS} días o menos, así que puede ser una falla. "
            f"Conviene avisarle a Raf.")


def _send(text: str) -> None:
    from automations.shared.slack_metrics_post import _client
    cl = _client()
    ch = cl.conversations_open(users=EVE_SLACK_ID)["channel"]["id"]
    cl.chat_postMessage(channel=ch, text=text)


def _open_tab(client):
    from automations.ov_sales_board.sheet_import import BRIDGE_SHEET_ID
    import gspread
    sh = client.open_by_key(BRIDGE_SHEET_ID)
    try:
        return sh.worksheet(TAB)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=TAB, rows=400, cols=len(HEADER))
        ws.update(values=[HEADER], range_name="A1", value_input_option="RAW")
        return ws


def check(recs: List[dict], today: dt.date, ws=None, send=_send) -> Optional[int]:
    """Log today's delay; DM Eve when it is past MAX_DAYS. Returns the days behind."""
    through = last_sale(recs)
    if through is None:
        print("  [lag] no sale dates in the lines -- nothing to measure")
        return None
    behind = (today - through).days
    print(f"  [lag] Charter loaded through {through}: {behind} day(s) behind")
    if ws is None:
        from automations.recruiting_report.fill import _client
        ws = _open_tab(_client())
    values = ws.get_all_values()
    alerted = ""
    if ALERT and behind > MAX_DAYS:
        if already_alerted(values, through):
            print("  [lag] Eve already knows about this date")
        else:
            try:
                send(message(through, behind))
                alerted = "yes"
                print("  [lag] DM sent to Eve")
            except Exception as e:  # noqa: BLE001 -- logged blank, so tomorrow retries
                print(f"  ⚠ [lag] DM failed: {type(e).__name__}: {str(e)[:200]}")
    same_day = any(r and r[0] == today.isoformat() for r in values[1:])
    if alerted or not same_day:          # a same-day rerun adds no second row
        ws.append_row([today.isoformat(), through.isoformat(), behind, len(recs), alerted],
                      value_input_option="RAW")
    return behind


def main() -> int:
    from automations.ov_sales_board.spectrum import load_order_lines
    from automations.recruiting_report.fill import _client
    lines, saved = load_order_lines(_client())
    through, today = last_sale(lines), dt.date.today()
    if through is None:
        print("no lines in the bridge")
        return 1
    behind = (today - through).days
    print(f"{len(lines)} line(s) ({saved}); through {through}; {behind} day(s) behind")
    print("would DM Eve: " + (message(through, behind) if behind > MAX_DAYS else "no"))
    return 0


if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    sys.exit(main())
