"""After-midnight lines to the text group, the same night.

Samuel Acay, Slack 2026-12-05: "How can I set up Lucy to continue working after
11:47? ... Lucy stopped recording the last lines that the guys made after 12
o'clock." His "A Players Orlando" group's last text on Fri 12/4 was 11:47 PM ET
at 49; the laptop's 2am re-read found Maria Paola Villalobos at 8 NL, not 4 --
53. Megan: "he wants it at night".

WHY THE GROUP NEVER SAW THEM. Two stops, both at midnight:
  * the office laptop read sales noon to 11:59 PM, then nothing until its 2am
    re-read of the finished day (sales_closeout.py);
  * post.run only looks at TODAY's relay rows (Lucy 1's date), so once
    Lucy 1's clock passes midnight the finished day's row is never read again
    -- the 2am numbers land in the sheet and stop there.

THE FIX, BOTH HALVES. The laptop of an office in config.LATE_NIGHT_OFFICES
re-reads the day just ended every 10 minutes from midnight until its 2am
final. This module is the other half, on Lucy 1: every 5 minutes it reads
YESTERDAY's row for those offices, and when a rep's count went up since the
group's last text, it texts the whole board again with a flame on who moved.
The text after the 2am read is titled FINAL. Nothing moved, nothing sent.

Before Lucy 1's midnight, post.run still reads that office's row as "today"
and texts it as usual -- an Eastern office's 12:00-12:59 AM lines go out that
way. This picks up from Lucy 1's midnight on.

Lucy 1 only. Nothing here ships to an office laptop.

  python -m automations.icd_alerts.late_lines                 # dry run, yesterday
  python -m automations.icd_alerts.late_lines --day 2026-12-04 --office samuel
  python -m automations.icd_alerts.late_lines --send
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Dict, Optional

# THE FIRST DAY THIS COVERS. Went live Sat 12/5 ("go live tonight", Megan):
# without this, Lucy 1's first daytime pass would have texted a FINAL for Fri
# 12/4 into the group that morning -- a text nobody asked for at that hour.
FIRST_DAY = dt.date(2026, 12, 5)

# How often Lucy 1 looks, in minutes. The laptop reads every 10 after
# midnight, so 5 means a late line waits at most ~5 minutes for its text.
EVERY_MIN = 5

STATE = (Path.home() / ".config" / "recruiting-report"
         / "icd_late_lines.json")


def due(now: Optional[dt.datetime] = None) -> bool:
    now = now or dt.datetime.now()
    return now.minute % EVERY_MIN == 0


def _offices():
    from automations.icd_alerts import config as C
    return C.LATE_NIGHT_OFFICES


def _read_state() -> Dict:
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}


def _save(day: dt.date, key: str, seen: str, final: bool) -> None:
    state = _read_state()
    rec = state.setdefault(day.isoformat(), {})
    rec[key] = {"seen": seen, "final": bool(final)}
    keep = (day - dt.timedelta(days=7)).isoformat()
    state = {d: v for d, v in state.items() if d >= keep}
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state, indent=2, sort_keys=True))
    except OSError:
        pass


def _stamp(local_time_cell: str) -> Optional[dt.datetime]:
    """The laptop's own clock on its last relay ("2026-12-05 2:02:09")."""
    s = (local_time_cell or "").strip()
    try:
        date_part, time_part = s.split()[:2]
        h, m = [int(x) for x in time_part.split(":")[:2]]
        return dt.datetime.combine(dt.date.fromisoformat(date_part),
                                   dt.time(h, m))
    except (ValueError, IndexError):
        return None


def is_final(local_time_cell: str, day: dt.date) -> bool:
    """Was this relay the 2am read of the finished day (or later)?"""
    from automations.icd_alerts import config as C
    st = _stamp(local_time_cell)
    if st is None:
        return False
    final_at = dt.datetime.combine(
        day + dt.timedelta(days=1), dt.time(*C.SALES_CATCHUP_AFTER_HHMM))
    return st >= final_at


def after_midnight(local_time_cell: str, day: dt.date) -> bool:
    st = _stamp(local_time_cell)
    return st is not None and st.date() > day


def title(day: dt.date, final: bool) -> str:
    # Built by hand: no %-d (Windows).
    label = "%s %d/%d" % (day.strftime("%A"), day.month, day.day)
    return ("FINAL for %s" % label) if final else (
        "%s - lines after midnight" % label)


def with_kept_extras(merged_sales: Dict, last_sales: Dict, names) -> Dict:
    """What to write back: the new sales high-water, plus any non-sales keys
    (the credit-check counts) the row was already carrying."""
    out = {k: dict(v) for k, v in (merged_sales or {}).items()}
    for rep, m in (last_sales or {}).items():
        if not isinstance(m, dict):
            continue
        for k, v in m.items():
            if k not in names:
                out.setdefault(str(rep), {})[k] = v
    return out


def post_late_lines(day: Optional[dt.date] = None, *, send: bool = False,
                    only: Optional[str] = None, log=print) -> int:
    """Text yesterday's board to each LATE_NIGHT_OFFICES group whose numbers
    went up since its last text. Returns how many groups were texted (or
    would be, on a dry run). One office failing never costs another."""
    from automations.icd_alerts import post as P
    from automations.icd_alerts import offices as O
    from automations.icd_alerts import rep_names as RN
    from automations.shared.sale_hype import shape as H_SHAPE

    day = day or (dt.date.today() - dt.timedelta(days=1))
    if send and day < FIRST_DAY:
        return 0
    offices = {k for k in _offices() if not only or k == only.strip().lower()}
    done = _read_state().get(day.isoformat()) or {}
    # CHEAP ONCE THE DAY IS CLOSED: after each office's FINAL, no Sheets read.
    if send and all((done.get(k) or {}).get("final") for k in offices):
        return 0

    tab = P._relay_tab()
    texts = P.approved_texts(tab.spreadsheet)
    from automations.icd_alerts import knocks_post as _KP
    can_text = _KP._can_text() if texts else False
    name_fixes = None
    texts_out = P._TextSender(send=send, log=log)
    sent = 0
    try:
        for rownum, row in P._rows_for(day, tab):
            key = (row[P.COL_OFFICE] or "").strip().lower()
            if key not in offices:
                continue
            try:
                row = list(row) + [""] * (P.COL_MACHINES + 1 - len(row))
                local = (row[P.COL_LOCAL_TIME] or "").strip()
                mine = done.get(key) or {}
                if send and (mine.get("final") or mine.get("seen") == local):
                    continue                    # nothing relayed since
                final = is_final(local, day)
                if not O.is_enrolled(key):
                    log("%-10s late lines: not enrolled/active -- skipped" % key)
                    continue
                groups = texts.get(key) or []
                if not groups:
                    log("%-10s late lines: no approved text group -- skipped" % key)
                    continue
                if key in P.TEXT_PAUSED:
                    log("%-10s late lines: texts paused -- %s"
                        % (key, P.TEXT_PAUSED[key]))
                    continue
                office = O.get(key)
                sales = P._loads(row[P.COL_SALES]) or {}
                last_sales = P._loads(row[P.COL_LAST_POSTED_SALES])
                if not last_sales:
                    # The group got nothing that day: this would be the whole
                    # day at once, which is not "the late lines".
                    log("%-10s late lines: nothing was texted on %s -- skipped"
                        % (key, day.isoformat()))
                    if send:
                        _save(day, key, local, final)
                    continue
                moved, merged, _ = P.decide_sales(sales, last_sales,
                                                  office.campaign)
                if not moved:
                    log("%-10s late lines: %s unchanged since the last text "
                        "(relay %s)%s" % (key, day.isoformat(), local or "?",
                                          " -- day closed" if final else ""))
                    if send:
                        _save(day, key, local, final)
                    continue
                if send and not can_text:
                    log("%-10s late lines: this machine cannot send iMessage "
                        "-- skipped" % key)
                    continue
                if name_fixes is None:
                    name_fixes = RN.load(tab.spreadsheet)
                show = RN.day_resolver(RN.resolver(name_fixes, key), key, day)
                board, _ = P._standings_board(key, day, office, merged, moved,
                                              show, tab, None, log)
                if not board:
                    continue
                text = board
                if after_midnight(local, day):
                    text = title(day, final) + "\n\n" + board
                log("%-10s late lines for %s: %s moved since the last text "
                    "(relay %s)" % (key, day.isoformat(), ", ".join(moved),
                                    local or "?"))
                sent += 1
                if not send:
                    log("---- would text %s ----\n%s\n----"
                        % (", ".join(repr(t.get("channel_name") or "")
                                     for t in groups), text))
                    continue
                for t in groups:
                    texts_out.add(key, "late lines",
                                  t.get("channel_name") or "", text, t)
                # The row now matches what the group saw, so the next pass
                # only texts what is newer still.
                names = H_SHAPE(office.campaign).metrics
                tab.update_cell(rownum, P.COL_LAST_POSTED_SALES + 1,
                                json.dumps(with_kept_extras(
                                    merged, last_sales, names)))
                tab.update_cell(rownum, P.COL_POSTED_AT + 1,
                                dt.datetime.now().isoformat(timespec="seconds"))
                _save(day, key, local, final)
            except Exception as e:  # noqa: BLE001 -- one office, never the rest
                log("%-10s late lines FAILED: %s: %s"
                    % (key, type(e).__name__, str(e)[:160]))
    finally:
        texts_out.finish()
    return sent


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--send", action="store_true",
                    help="actually text (default is a dry run)")
    ap.add_argument("--day", help="YYYY-MM-DD (default: yesterday)")
    ap.add_argument("--office", help="one office key, e.g. samuel")
    args = ap.parse_args(argv)
    day = dt.date.fromisoformat(args.day) if args.day else None
    from automations.icd_alerts import post as P
    with P._Lock() as lock:
        if not lock.held:
            # The poster's tick owns 'Last Posted' right now.
            print("another poster run is already going -- skipping this tick")
            return 0
        if args.send:
            P.assert_posting_as_lucy()
        post_late_lines(day, send=args.send, only=args.office)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
