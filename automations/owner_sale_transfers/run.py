"""Owner Sales Board transfers -- sale_transfers.py for an OWNER's own board.

WHY. Same problem as on Raf's board: a new rep sells under someone else's
SaraPlus login, Lucy ECO puts the sale on the LOGIN's row, and the rep fills
the office's "Sales Transfers" form. This moves exactly those sales the next
morning: minus on the login's row, plus on the rep's (Eve 2026-12-03, Cy first).

SOURCE, per board in config.json:
  workbook  the owner's Sales Board (sheet_id)
  tab       form_tab -- the form's responses (Cy: 'Sales Transfer')
  columns   found by header text, exactly as sale_transfers.HEADERS
TARGET: 'Sales Board WE <m.d>' of the sale's week -> that day's block ->
  Int / Int Up / DTV / NL on the rep rows (names in col `name_col`, B on the
  Fiber template -- Raf's board has them in C, which is what the shared
  planner reads, so the grid is handed over with the names copied into C;
  only day-block cells are ever written).

ALL THE RULES ARE sale_transfers.py's (one sale once, all-or-nothing per form
row, never a guessed name, roll-call days, catch-up of late forms <= 7 days,
bonus lines skipped). The record of moved sales is its own file per owner, on
Lucy 1 like Raf's, so the two never mix.

Manual:  python -m automations.owner_sale_transfers.run [--date YYYY-MM-DD]
         [--owner "Cyrus Wade"] [--apply] [--force]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.alphalete_sales_board import sale_transfers as ST
from automations.owner_live_board.run import normalize_banners, week_tab_title
from automations.rep_sales_fill import board as B

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "config.json"
STATE_DIR = ST.STATE_PATH.parent
EVE = ST.EVE


def load_config() -> List[Dict]:
    return json.loads(CONFIG.read_text(encoding="utf-8"))["boards"]


def _slug(owner: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", owner.lower()).strip("_")


# Cy's form names the internet SPEED ('ATT - New Internet 300/500/1000/5000'),
# and reps repeat it in the quantity answer: "Internet 1000 - 1". The shared
# quantity reader would take the 1000 for a count and leave the row for a
# person. Every speed is one New Internet (Eve 2026-12-03), so the speed is
# dropped from the quantity text before it is read.
_SPEED = re.compile(r"(internet|int)\s*(?:air\s*)?\b(?:300|500|1000|5000|1\s*gig|2\s*gig|5\s*gig)\b",
                    re.I)


# 'ATT - Internet Air' is an UPGRADE on Cy's board, not a New Internet (Eve
# 2026-12-03: "AIR = upgrade"). The shared reader would see 'internet' and say
# Int, so Air is renamed to Upgrade -- in the product AND the quantity answer
# ("Air - 1") -- before anything reads it.
_AIR = re.compile(r"\b(?:internet\s+)?air\b", re.I)


def clean_product(text: str) -> str:
    return _AIR.sub("Upgrade", text or "")


def clean_qty(text: str) -> str:
    return _SPEED.sub(r"\1", clean_product(text))


def read_form(values) -> List[Dict]:
    return [dict(t, product=clean_product(t.get("product", "")),
                 qty=clean_qty(t.get("qty", ""))) for t in ST.read_form(values)]


def state_path(owner: str) -> Path:
    return STATE_DIR / ("owner_sale_transfers_%s.json" % _slug(owner))


def view(grid, name_col: int):
    """The grid as the shared planner expects it: 'TUE' -> 'TUES' and the rep
    names copied into col C (B.NAME_COL). Writes only ever go to day-block
    columns, so the copy is never written back."""
    g = normalize_banners(grid)
    if name_col == B.NAME_COL:
        return g
    for row in g:
        while len(row) < max(name_col, B.NAME_COL):
            row.append("")
        row[B.NAME_COL - 1] = row[name_col - 1]
    return g


def open_week(book, day: dt.date, prefix: str):
    title = week_tab_title([w.title for w in book.worksheets()], day, prefix)
    if not title:
        raise RuntimeError("no '%s WE ...' tab for the week of %s"
                           % (prefix, day.isoformat()))
    return book.worksheet(title)


def move_day(book, cfg: Dict, day: dt.date, todo: List[Dict], apply: bool
             ) -> Tuple[List[Dict], List[str]]:
    ws = open_week(book, day, cfg.get("tab_prefix", "Sales Board"))
    grid = view(ws.get_all_values(), int(cfg.get("name_col", 2)))
    aliases = {k.strip().upper(): v for k, v in (cfg.get("aliases") or {}).items()}
    updates, moved, notes = ST.plan(grid, day, todo, aliases)
    print("tab %r, %s: %d cell(s) to change" % (ws.title, day.strftime("%A"), len(updates)))
    if apply and updates:
        ws.batch_update(updates, value_input_option="USER_ENTERED")
        stamp = dt.date.today().isoformat()
        path = state_path(cfg["owner"])
        done = ST.load_state(path)
        done.update({t["key"]: stamp for t in moved})
        ST.save_state(done, path)
    return moved, notes


def alert(owner: str, problems: List[str], apply: bool) -> None:
    """Same as Raf's: one thread a week in #claudecorrections, Eve tagged,
    each problem posted once. Only from Lucy."""
    seen_path = STATE_DIR / ("owner_sale_transfers_alerted_%s.json" % _slug(owner))
    try:
        seen = json.loads(seen_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        seen = {}
    new = [p for p in problems if p not in seen]
    if not new:
        return
    today = dt.date.today()
    sunday = today + dt.timedelta(days=(6 - today.weekday()))
    key = "owner_sale_transfers_%s_we%s" % (_slug(owner), sunday.strftime("%m%d"))
    head = ("<@%s> %s's Sales Board: %d sale transfer(s) from the form could not "
            "be moved -- please check" % (EVE, owner, len(new)))
    body = ["- " + p for p in new] + [
        "", "Fix the form row (or the board), then: "
        "`python -m automations.owner_sale_transfers.run --owner \"%s\" "
        "--date <day after the sale> --apply`" % owner]
    try:
        from automations.shared import incident_thread as inc
        if apply and not inc.is_lucy():
            print("(alert NOT posted: this machine is not Lucy)\n  " + head)
            return
        got = inc.open_or_followup(
            key=key, title=head, body=body, label="Sale transfers - %s" % owner,
            channel_line="%s's Sales Board: sale transfers that could not be moved "
                         "-- week ending %s" % (owner, sunday.strftime("%m/%d")),
            max_age_days=7, max_followups=1000, dry_run=not apply)
        if got and not got.get("new"):
            if not apply:
                print("[alert] DRY-RUN reply:\n" + "\n".join([head] + body))
            else:
                inc._send(inc._client(), inc.CHANNEL, [head] + body, thread_ts=got["ts"])
    except Exception as e:  # noqa: BLE001 -- an alert must never break the move
        print("alert failed: %s: %s" % (type(e).__name__, str(e)[:120]))
        return
    if not apply:
        return
    seen.update({p: today.isoformat() for p in new})
    cutoff = (today - dt.timedelta(days=30)).isoformat()
    seen = {k: v for k, v in seen.items() if v >= cutoff}
    seen_path.parent.mkdir(parents=True, exist_ok=True)
    seen_path.write_text(json.dumps(seen, indent=1, sort_keys=True), encoding="utf-8")


def sync_closed_week(book, apply: bool) -> bool:
    """This week's tab takes last week's numbers again. True = done (or, in a
    preview, shown); False = it failed and a person has to look."""
    print("\nlast week's tab changed -- re-reading it into this week's tab:")
    try:
        from automations.alphalete_sales_board import week_roll as W
        from zoneinfo import ZoneInfo
        today = dt.datetime.now(ZoneInfo("America/Chicago")).date()
        W.sync_closed_week(book, today, apply)
        return True
    except Exception as e:  # noqa: BLE001 -- the move itself already happened
        print("closed-week sync failed: %s: %s" % (type(e).__name__, str(e)[:200]))
        return False


def run_board(gc, cfg: Dict, day: dt.date, apply: bool, force: bool) -> int:
    owner = cfg["owner"]
    apply = apply and bool(cfg.get("apply"))
    print("\n=== %s -- sale transfers for %s (%s)%s ==="
          % (owner, day.isoformat(), day.strftime("%A"), "" if apply else " PREVIEW"))
    book = gc.open_by_key(cfg["sheet_id"])
    done = {} if force else ST.load_state(state_path(owner))
    form = book.worksheet(cfg.get("form_tab", "Sales Transfer")).get_all_values()
    todo, notes, late = ST.select(read_form(form), day, done)
    print("%d to move from the form" % len(todo))
    catchup = [t for t in late if t.get("catchup")]
    late = [t for t in late if not t.get("catchup")]

    moved: List[Dict] = []
    if todo:
        m, n = move_day(book, cfg, day, todo, apply)
        moved += m
        notes += n
    for d in sorted({t["date"] for t in catchup}):
        rows = [t for t in catchup if t["date"] == d]
        print("CATCH-UP %s: %d form row(s) sent in after that day closed" % (d, len(rows)))
        try:
            m, n = move_day(book, cfg, d, rows, apply)
        except RuntimeError as e:
            notes.append("catch-up %s: %s" % (d.isoformat(), e))
            continue
        moved += m
        notes += ["[catch-up %s] %s" % (d.strftime("%m/%d"), x) for x in n]

    for t in moved:
        print("  MOVED  %s: %s -> %s  [form row %d, sold %s]"
              % (ST._metrics_txt(t["metrics"]), t["from_board"], t["to_board"],
                 t["row"], t["date"].strftime("%m/%d")))
    for n in notes:
        print("  CHECK  " + n)
    for t in late:
        print("  LATE   form row %d: %s <- %s, %s on %s"
              % (t["row"], t["to"], t["from"], t["product"], t["date_raw"]))
    problems = [n for n in notes if ST.needs_person(n)]
    problems += ["form row %d: %s <- %s (sold %s): %s -- not moved"
                 % (t["row"], t["to"], t["from"], t["date_raw"], t["problem"])
                 for t in late if ST.missed_by_close(t) and t.get("problem")]
    if ST.moved_into_closed_week(moved):
        # Monday's roll already copied last week's tab, so this week's 'last
        # week' cells and history line are behind. Re-read them the way Raf's
        # board does (week_roll --sync-closed-week); a person is told only if
        # that fails (Eve 2026-12-07, after Tyler Holt's 12/5 transfer).
        if not sync_closed_week(book, apply):
            problems.append("a sale was moved on LAST week's tab after the new week's "
                            "tab was made -- check the rep's 'last week' number on "
                            "this week's tab")
    if problems:
        alert(owner, problems, apply)
    return len(moved)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--date", help="the day to close (YYYY-MM-DD); default yesterday")
    ap.add_argument("--owner", help="only this owner (config.json 'owner')")
    ap.add_argument("--apply", action="store_true", help="write the board")
    ap.add_argument("--force", action="store_true", help="ignore the already-moved record")
    a = ap.parse_args(argv)
    day = (dt.date.fromisoformat(a.date) if a.date
           else dt.date.today() - dt.timedelta(days=1))
    from automations.recruiting_report.fill import _client
    gc = _client()
    rc = 0
    for cfg in load_config():
        if a.owner and cfg["owner"].lower() != a.owner.lower():
            continue
        try:
            run_board(gc, cfg, day, a.apply, a.force)
        except Exception as e:  # noqa: BLE001 -- one owner never stops the next
            print("FAILED %s: %s: %s" % (cfg["owner"], type(e).__name__, str(e)[:300]))
            rc = 1
    if not a.apply:
        print("\npreview only -- re-run with --apply to write.")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
