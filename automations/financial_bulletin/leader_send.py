"""Org Finances for ONE leader's org, emailed to that leader.

Rafael 2026-12-24, on the Org Finances mail: "Can we make [one] of these for
specific individuals org and have it emailed to them directly? So if we can do
it Colten, Carlos & Saliks org that be awesome."

Same numbers and same look as Raf's mail, with only the owners who are the
leader or sit under them on the 'Org Tree' tab. Runs right after Raf's, at the
end of the Financial Report.

    python -m automations.financial_bulletin.leader_send                    # DRY RUN, all
    python -m automations.financial_bulletin.leader_send --only salik
    python -m automations.financial_bulletin.leader_send --send --to me@x   # sample
    python -m automations.financial_bulletin.leader_send --send             # the leaders

The tables are drawn in a workbook this machine's account creates for itself
(nobody else can open it), one tab per leader. No shared workbook is written.

Starr (same mail) isn't on Double Entry: hers come from the books emailed by her
bookkeeper (emailed_books), so her mail goes out only when new ones arrive.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from automations.board_emails import boards as B
from automations.board_emails import email_send as ES
from automations.financial_bulletin import email_send as E
from automations.financial_bulletin import emailed_books
from automations.financial_bulletin import run as FB
from automations.org_sales_board import screenshot_email as SE
from automations.recruiting_report import fill as rfill

# Eve approved the samples 2026-12-24. False = the weekly pass does nothing.
LIVE = True
# Emailed books older than this many days past their week column are not mailed:
# no new books came, so it would be the same report again.
STALE_DAYS = 14


@dataclass(frozen=True)
class Leader:
    key: str
    head: str      # the name on the Org Tree
    title: str
    email: str
    cc: Tuple[str, ...] = ()
    note: str = ""       # one line at the top of the mail
    # Owners whose numbers come from the emailed books instead of the Focus tabs.
    # Named here because the Org Tree only holds Raf's org.
    emailed: Tuple[str, ...] = ()


LEADERS = [
    Leader("colten", "Colten Wright", "Colten's Org", "coltenwrightsc@gmail.com",
           note="Joseph Delgado isn't included: his books are kept by a different "
                "bookkeeping hub, so we don't have his financials."),
    Leader("carlos", "Carlos Hidalgo", "Carlos's Org", "CarlosHidalgo349@gmail.com",
           cc=(B.MAUD,)),
    Leader("salik", "Salik Malick", "Salik's Org", "salikmallick6@gmail.com"),
    # Who Starr's org is: the promoting owner column of Smart Circle's weekly
    # 'Residential Rep Counts' mail (WE 12/12/26). JC Pascual is hers too, but
    # his office closed (12/18/26).
    Leader("starr", "Starr Rodenhurst", "Starr's Org", "starr.novamanagement@gmail.com",
           note="Money saved is the net cash position in the books: bank plus head "
                "office balance, minus credit cards. Indeed spend is the full Ads line.",
           emailed=("Starr Rodenhurst", "Oren Shezaf", "Miguel Zaragoza",
                    "Blue Mendoza", "Milly Villagrana")),
]
_CONFIG = Path.home() / ".config" / "recruiting-report"
_BOOK_ID_PATH = _CONFIG / "org_finances_leader_book.txt"


def _state_path(leader: Leader) -> Path:
    return _CONFIG / f"org_finances_last_sent_{leader.key}.txt"


def _book_id() -> str:
    """This machine's private drawing workbook, created on first use."""
    if _BOOK_ID_PATH.exists():
        return _BOOK_ID_PATH.read_text(encoding="utf-8").strip()
    import requests
    r = requests.post("https://sheets.googleapis.com/v4/spreadsheets",
                      headers={"Authorization": f"Bearer {SE._access_token()}"},
                      json={"properties": {"title": "Org Finances by leader (Lucy)"}},
                      timeout=60)
    r.raise_for_status()
    sid = r.json()["spreadsheetId"]
    _BOOK_ID_PATH.parent.mkdir(parents=True, exist_ok=True)
    _BOOK_ID_PATH.write_text(sid, encoding="utf-8")
    return sid


def _cc(msg) -> str:
    return f" cc {msg['Cc']}" if msg["Cc"] else ""


def _one(leader: Leader, owners, weeks, tree, a) -> None:
    weekly = a.send and not a.to
    if leader.emailed:
        owners = emailed_books.read_owners(list(leader.emailed))
        weeks = FB.pick_weeks(owners)
        if not weeks:
            raise RuntimeError("no emailed books found")
        names = list(owners)
        gone = [n for n in leader.emailed if n not in owners]
        if gone:
            print(f"org finances {leader.key}: no emailed book for {', '.join(gone)}")
    else:
        names = FB.line_of(owners, tree, leader.head)
    print(f"org finances {leader.key}: {', '.join(sorted(names))}")
    rows, marks, filt = FB.build_grid({o: owners[o] for o in names}, weeks,
                                      title=f"ORG FINANCES · {leader.title.upper()}")
    week = f"{weeks[-1]:%m/%d/%y}"
    state = _state_path(leader)
    if weekly and not a.force and state.exists() \
            and state.read_text(encoding="utf-8").strip() == week:
        print(f"org finances {leader.key}: week {week} already sent")
        return
    if leader.emailed and not a.force \
            and (ES.today_central() - weeks[-1]).days > STALE_DAYS:
        print(f"org finances {leader.key}: HELD, no emailed books since week {week}")
        if weekly:
            E._warn(f"el mail de {leader.title} NO salió: no llegaron libros nuevos, "
                    f"los últimos son de la semana {week}.")
        return
    share = E.filled_share(rows, len(weeks))
    if share < E.MIN_FILLED and not a.force:
        print(f"org finances {leader.key}: HELD, only {share:.0%} filled for {week}")
        if weekly:
            E._warn(f"el mail de {leader.title} NO salió: la semana {week} tiene "
                    f"solo {share:.0%} de los dueños llenos.")
        return

    sid = _book_id()
    FB.write(rows, marks, leader.title, sid, filt)
    sh = rfill.open_by_key(sid, rfill._client())
    ws = sh.worksheet(leader.title)
    run_day = ES.today_central()
    out = E.OUT / run_day.isoformat() / leader.key
    images = E.capture(sh, ws, rfill._retry(ws.get_all_values), out, sheet_id=sid)
    to = [a.to] if a.to else [leader.email]
    books = E.books_through(week)
    board = B.Board(key=f"org-finances-{leader.key}",
                    name=f"{E.NAME} — {leader.title} — books through {books}",
                    build_pngs=lambda: None, to=to, note=leader.note,
                    drive_folder="", review_title="", report_id="", hub_name="",
                    subject=lambda _d: f"{E.NAME} — {leader.title} — WE {week} "
                                       f"(books through {books})")
    msg = ES.build_email(board, images, to, run_day)
    if leader.cc and not a.to:      # a sample's header names only the sample address
        msg["Cc"] = ", ".join(leader.cc)
    if not a.send:
        preview = out / "preview.html"
        preview.write_text(SE.preview_html(msg), encoding="utf-8")
        print(f"org finances {leader.key}: DRY RUN, would send '{msg['Subject']}' "
              f"to {msg['To']}{_cc(msg)}; preview {preview}")
        return
    SE.send(msg)
    print(f"org finances {leader.key}: sent '{msg['Subject']}' to {msg['To']}{_cc(msg)}")
    if weekly:
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(week, encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--send", action="store_true", help="actually send (default: dry run)")
    ap.add_argument("--to", default=None, help="send to this address INSTEAD of the leader")
    ap.add_argument("--only", default=None, choices=[x.key for x in LEADERS])
    ap.add_argument("--force", action="store_true", help="send even if held or already sent")
    a = ap.parse_args(argv)
    if a.send and not a.to and not LIVE:
        print("org finances by leader: not live yet — use --to for a sample")
        return 1
    owners, _src = FB.read_owners()
    if not a.only or a.only == "carlos":      # the only line with such offices
        for name, series in FB.read_direct_offices().items():
            owners.setdefault(name, series)
    weeks = FB.pick_weeks(owners)
    tree = FB.read_org_tree()
    failed = 0
    for leader in LEADERS:
        if a.only and leader.key != a.only:
            continue
        try:
            _one(leader, owners, weeks, tree, a)
        except Exception as e:  # noqa: BLE001 — one leader never costs the others theirs
            failed += 1
            print(f"org finances {leader.key}: FAILED {type(e).__name__}: {str(e)[:200]}")
            if a.send and not a.to:
                E._warn(f"el mail de {leader.title} NO salió por un error: "
                        f"{type(e).__name__}: {str(e)[:150]}")
    return 1 if failed else 0


def weekly_pass() -> None:
    """The step after Raf's mail. Never raises; an error reaches Eve."""
    if not LIVE or "unittest" in sys.modules:   # a test run never mails an owner
        return
    try:
        main(["--send"])
    except Exception as e:  # noqa: BLE001
        E._warn(f"los mails por org NO salieron por un error: "
                f"{type(e).__name__}: {str(e)[:150]}")


if __name__ == "__main__":
    sys.exit(main())
