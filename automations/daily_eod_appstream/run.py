"""Daily EOD AppStream — 1st round, booked to 2nd, 2nd round retention by email (Camila, 2026-10-07).

Replaces the 'DAILY EOD APPSTREAM' sheet Perli fills by hand and sends to
Camila every evening as a screenshot plus a list of the offices in red.
ONE email a day (weekly red list, day's red list, table, 1st round scorecards link — each in its own box), Mon-Sat, 6 PM Central; LIVE to Camila since 2026-10-07.

Camila's ask, in her words: "1st round showed, # booked to 2nd porcentaje de
eso y despues 2nd round retention con porcentaje. Arriba de 50% en verde,
abajo de 49% en rojo para 2nd round con un summary que me haga una lista de
las oficinas en rojo con su porcentaje."

WHERE EACH NUMBER COMES FROM — ApplicantStream -> Reports -> Retention Details
(p=701), one office at a time, the current Sun-Sat week, one column per day:
    1st B      'Total First Interviews'
    1st S      'First Interviews Showed Up'
    %          1st S / 1st B
    B to 2nd   'First Showed Up Booked Second'
    %          B to 2nd / 1st S
    2nd B      'Total Second Interviews'
    2nd S      'Second Interviews Showed Up'
    %          2nd S / 2nd B      <- the one Camila grades: >=50% green, <50% red
Checked against Perli's sheet (Andre Burton, Mon W/E 10/04):
43, 21, 49% | 3, 14% | 8, 5, 63%  — every % is computed the same way here.

WHICH OFFICES: every office with a 1st round on Camila's ARS web in the last
two weeks (first_to_second_below_mark/web_roster.py) — the same roster the
Below the Mark board uses — and the same owner -> office id lookup. Until
2026-12-04 it was 'Interviewers Retention (Interviewer)', stale since 10/25.

SAME DAY (Camila, 2026-10-28: "que los martes me llegue lunes y martes ... sino
va muy atrasado"): the 6 PM CT mail reports THAT day, and the columns
accumulate -- Monday .. today, one 8-col group per day, then WEEKLY TOTALS
(the sum of the days shown). Until 10/28 it was a dia vencido (yesterday;
Monday reported Saturday). Today's column can still be short at 6 PM --
Camila's call. Every run re-pulls the whole week, so a late AppStream edit to an
earlier day shows up in the next mail. Nothing is stored between runs.

THE RED LIST is the report day's 2nd round % under 50%, alphabetical, the way
Perli writes it. An office with no 2nd rounds booked that day has no % and is
not red.

THE WEEKLY RED LIST (Camila, 2026-10-12: "que me mande un mensaje con las
oficinas que estan en rojo en el weekly total cada dia") is the same rule on
the WEEKLY TOTALS column (Monday .. report day). It went out as a second
email for one day; since 2026-10-13 (Eve: "en un mismo mail, pero cuadros
separados") it is its own BOX at the top of the one email. Email
only -- Camila does not want it on Slack (Eve, 2026-10-12).

    python -m automations.daily_eod_appstream.run --dry-run       # preview only
    python -m automations.daily_eod_appstream.run                 # mail to TEST_TO (Eve)
    python -m automations.daily_eod_appstream.run --production    # mail to Camila
    python -m automations.daily_eod_appstream.run --scheduled --production   # the 6 PM CT pass
    python -m automations.daily_eod_appstream.run --date 2026-10-06 --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:                                   # accents are safe on the Windows console
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "output" / "daily_eod_appstream"

ARS_MGMT_SHEET = "1l4Q0SreuddKZrgXwb9MytF-EdPZH-H1hLsa69epq-n8"   # ARS Management 2.0

PROD_TO = ["camilahornosk@gmail.com",
           "perlafalabella@gmail.com",        # Perli (Camila, 2026-10-28)
           "eve@alphaletemarketing.com"]      # Eve copied to watch it go out
TEST_TO = ["eve@alphaletemarketing.com"]   # hand runs without --production

# 6 PM CENTRAL, always (Eve 2026-10-07): 20:00 Argentina while the US is on
# daylight time, 21:00 Argentina after Nov 1. launchd fires on the Lucy's LOCAL
# clock at several hours; --scheduled lets through only the fire that is this
# hour in Central, so it is right whatever zone the machine's clock is set to.
SEND_TZ, SEND_HOUR = "America/Chicago", 18

GREEN_AT = 50          # 2nd round %, as SHOWN (whole number): >= green, < red

DAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]

# fetch_office metric key -> our field. first_showed_booked_2nd is registered by
# first_to_second_below_mark.appstream (it is not in the shared METRICS map).
FIELDS = {
    "first_booked": "b1",
    "first_showed": "s1",
    "first_showed_booked_2nd": "b2nd",
    "second_booked": "b2",
    "second_showed": "s2",
}

# Owner -> office id, checked BEFORE the shared lookup: owners it misses, and
# ones where it points at an office Lucy Reports cannot open. Kept HERE so the
# Below the Mark board is not changed as a side effect. Raf's ids per
# megan-overrides.md ruling 6.
EXTRA_OFFICES = {
    "Raf Hildago 2nd F": "23965",      # sic — the roster tab's spelling
    "Raf Hidalgo 3rd F": "24065",
    "Ellen Dent": "21597",             # Lucy's lookup said 15825 (no access); Camila's
                                       # screenshot of Lucy Reports' offices: Vanguard 21597
    "Salik Mallik": "21328",           # Muhammad UI Haque's AppStream (Camila + Eve
                                       # 2026-10-07); Waqar 23363 is not open to Lucy
}

GREEN_BG, RED_BG = "#57bb8a", "#e06666"


# ----------------------------------------------------------------- the math
def pct(num: Optional[float], den: Optional[float]) -> Optional[float]:
    if not den:
        return None
    return (num or 0) / den


def day_row(raw: Dict[str, Dict[str, Optional[float]]], day: str) -> Dict[str, int]:
    return {f: int((raw.get(m) or {}).get(day) or 0) for m, f in FIELDS.items()}


def report_day_for(today: dt.date) -> dt.date:
    """The day the mail reports on: the send day itself (Camila 10/28).
    Sunday has no mail; a hand run on Sunday reports Saturday."""
    return today - dt.timedelta(days=1) if today.weekday() == 6 else today


def shown_days(report_day: dt.date) -> List[dt.date]:
    """Monday .. report_day of that AppStream (Sun-Sat) week -- the columns
    accumulate through the week, like Perli's sheet."""
    monday = report_day - dt.timedelta(days=report_day.weekday())
    return [monday + dt.timedelta(days=i) for i in range(report_day.weekday() + 1)]


def sum_rows(rows: List[Dict[str, int]]) -> Dict[str, int]:
    return {f: sum(r[f] for r in rows) for f in FIELDS.values()}


def red_list(today: Dict[str, Dict[str, int]]) -> List[Tuple[str, float]]:
    """Owners whose 2nd round % that day is under GREEN_AT, alphabetical."""
    out = []
    for owner in sorted(today, key=str.lower):
        p = pct(today[owner]["s2"], today[owner]["b2"])
        if p is not None and whole_pct(p) < GREEN_AT:
            out.append((owner, p))
    return out


# ------------------------------------------------------------------- render
def whole_pct(p: float) -> int:
    """62.5% -> 63, the way Sheets shows it (Python's round() would say 62)."""
    return int(p * 100 + 0.5)


def _fmt_pct(p: Optional[float]) -> str:
    return "" if p is None else f"{whole_pct(p)}%"


# Cells carry NO inline style: border, padding, size and alignment come from the
# <table>/<tr> attributes. Styling every cell made the mail ~310 KB, past
# Gmail's 102 KB clip — Gmail cut it and hung the signature photo below as a
# "noname" attachment (Eve 10/19). Keep it that way.
MAX_HTML_BYTES = 102_000


def _cells(r: Dict[str, int]) -> str:
    p2 = pct(r["s2"], r["b2"])
    bg = "" if p2 is None else (GREEN_BG if whole_pct(p2) >= GREEN_AT else RED_BG)
    vals = [r["b1"], r["s1"], _fmt_pct(pct(r["s1"], r["b1"])),
            r["b2nd"], _fmt_pct(pct(r["b2nd"], r["s1"])),
            r["b2"], r["s2"]]
    out = "".join(f'<td>{v}</td>' for v in vals)
    out += f'<td bgcolor="{bg or "#fff"}"><b>{_fmt_pct(p2)}</b></td>'
    return out


def table_html(blocks: List[Tuple[str, Dict[str, Dict[str, int]]]]) -> str:
    """blocks: [(header, {owner: row}), ...] laid side by side, one 8-col group each."""
    heads = ["1st B", "1st S", "%", "B to 2nd", "%", "2nd B", "2nd S", "%"]
    th = ("border:1px solid #999;padding:3px 6px;background:#d9d9d9;"
          "font-size:12px;white-space:nowrap")
    top = "".join(f'<th style="{th};background:#00ffff" colspan="8">{html.escape(h)}</th>'
                  for h, _ in blocks)
    sub = "".join(f'<th style="{th}">{h}</th>' for h in heads) * len(blocks)
    owners = sorted(blocks[0][1], key=str.lower)
    rows = []
    for owner in owners:
        rows.append(f'<tr align="center"><td align="left"><b>'
                    f'{html.escape(owner)}</b></td>'
                    + "".join(_cells(b[owner]) for _, b in blocks) + '</tr>')
    rows.append(f'<tr align="center"><td align="left" bgcolor="#eeeeee"><b>TOTAL</b></td>'
                + "".join(_cells(sum_rows(list(b.values()))) for _, b in blocks) + '</tr>')
    return ('<table border="1" cellpadding="4" cellspacing="0" style="border-collapse:collapse;'
            'border-color:#999;font-size:12px;white-space:nowrap;'
            'font-family:Arial,Helvetica,sans-serif">'
            f'<tr><th style="{th}" rowspan="2">Office</th>{top}</tr>'
            f'<tr>{sub}</tr>' + "".join(rows) + '</table>')


def week_when(day: dt.date) -> str:
    """'Mon 10/5 – Sat 10/10': the days the WEEKLY TOTALS column adds up."""
    monday = shown_days(day)[0]
    return f"Mon {monday.month}/{monday.day} – {day:%a} {day.month}/{day.day}"


def red_html(reds: List[Tuple[str, float]], day: dt.date, when: str = "") -> str:
    when = when or f"{day:%A} {day.month}/{day.day}"
    if not reds:
        return (f'<p style="font-size:14px"><b>2nd round under 50% — {when}:</b> '
                'none 🎉</p>')
    items = "".join(f"<li>{html.escape(o)} {whole_pct(p)}%</li>" for o, p in reds)
    return ('<p style="font-size:14px;margin:0 0 4px"><b>2nd round under 50% '
            f'— {when} ({len(reds)}):</b></p><ul style="font-size:14px;margin:0 0 12px">'
            f'{items}</ul>')


def red_items_html(reds: List[Tuple[str, float]]) -> str:
    """Just the red offices, for inside a box whose title already says what/when."""
    if not reds:
        return '<p style="font-size:14px;margin:0">None under 50% 🎉</p>'
    items = "".join(f"<li>{html.escape(o)} {whole_pct(p)}%</li>" for o, p in reds)
    return f'<ul style="font-size:14px;margin:0;padding-left:20px">{items}</ul>'


def box_html(title: str, inner: str, color: str = "#555") -> str:
    """One bordered section of the mail, so each part reads as its own box."""
    return ('<table cellpadding="0" cellspacing="0" style="border:2px solid '
            f'{color};border-radius:6px;margin:0 0 16px;border-collapse:separate">'
            f'<tr><td style="background:{color};color:#fff;font-size:14px;'
            f'font-weight:bold;padding:6px 10px">{html.escape(title)}</td></tr>'
            f'<tr><td style="padding:10px">{inner}</td></tr></table>')


# Eve 2026-10-19: the numbers above say HOW MANY move on; the 1st Round
# Scorecards Board says how well each interviewer ran the call. Same mail,
# its own box at the bottom, link straight to its Week over Week tab
# (first_round_scorecards.board rewrites that tab in place every day, so the gid holds).
SCORECARDS_LINK = ("https://docs.google.com/spreadsheets/d/"
                   "1bPPYSr73QWwfzsW3BziyJyXysnj-segpCGUE1P447-s/edit#gid=1971109225")


def scorecards_html() -> str:
    return ('<p style="margin:0 0 6px">How well each interviewer runs the 1st round: '
            "Lucy scores every recorded interview out of 100 against that office's script. "
            "The <b>Week over Week</b> tab shows each interviewer's weekly score side by side "
            '(▲ better / ▼ worse than her week before). Updated every day.</p>'
            f'<p style="margin:0"><a href="{SCORECARDS_LINK}">'
            '1st Round Scorecards Board → Week over Week</a></p>')


def gaps_html(gaps: List[str]) -> str:
    if not gaps:
        return ""
    items = "".join(f"<li>{html.escape(g)}</li>" for g in gaps)
    return ('<p style="font-size:12px;color:#8a0000;margin:12px 0 4px">'
            f'<b>Could not pull ({len(gaps)}):</b></p>'
            f'<ul style="font-size:12px;color:#8a0000">{items}</ul>')


# --------------------------------------------------------------------- pull
def load_owners(today: Optional[dt.date] = None) -> List[str]:
    """Every office with a 1st round on Camila's ARS web in the last two weeks.
    It was the newest box of 'Interviewers Retention (Interviewer)', which
    stopped being filled after the week of 10/25 -- so new offices never showed
    and gone ones stayed (Eve, 2026-12-04)."""
    from automations.first_to_second_below_mark import web_roster
    today = today or dt.date.today()
    return list(web_roster.read(today - dt.timedelta(days=14), today))


def pull(owners: List[str], week_start: dt.date, *, logfn=print
         ) -> Tuple[Dict[str, dict], List[str]]:
    """{owner: raw per-day metrics} for one Sun-Sat week, one AppStream login."""
    from automations.recruiting_report import fetch_office
    from automations.first_to_second_below_mark import appstream as apst
    from automations.shared.tableau_patchright import appstream_direct_session

    apst._register_metric()
    index = apst.build_office_index()
    raw: Dict[str, dict] = {}
    gaps: List[str] = []
    targets = []
    for owner in owners:
        hit = ((EXTRA_OFFICES[owner], "") if owner in EXTRA_OFFICES
               else apst.resolve_office(owner, index))
        if hit is None:
            gaps.append(f"{owner}: no AppStream office id")
        else:
            targets.append((owner, hit[0], hit[1]))
    logfn(f"  AppStream: {len(targets)} offices, week starting {week_start}")
    with appstream_direct_session(verbose=False) as page:
        for owner, office_id, hint in targets:
            try:
                got = fetch_office.fetch_one_daily(page, office_id, hint, week_start)
            except Exception as exc:                      # noqa: BLE001
                gaps.append(f"{owner} (office {office_id}): {type(exc).__name__}: {exc}")
                continue
            if not got:
                gaps.append(f"{owner} (office {office_id}): no AppStream access")
                continue
            raw[owner] = got
            logfn(f"    ok  {owner} ({office_id})")
    return raw, gaps


# --------------------------------------------------------------------- main
def build_and_send(day: dt.date, *, production: bool, dry_run: bool,
                   from_cache: Optional[Path] = None, email: bool = True,
                   tab: Optional[str] = None, logfn=print) -> int:
    """`day` = the REPORT day (today, by default), not the send day."""
    from automations.shared import report_email

    week_start = day - dt.timedelta(days=(day.weekday() + 1) % 7)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cache = OUT_DIR / f"raw_{day.isoformat()}.json"
    if from_cache:
        data = json.loads(Path(from_cache).read_text(encoding="utf-8"))
        raw, gaps = data["raw"], data["gaps"]
    else:
        owners = load_owners(day)
        logfn(f"  roster: {len(owners)} owners")
        raw, gaps = pull(owners, week_start, logfn=logfn)
        cache.write_text(json.dumps({"raw": raw, "gaps": gaps}, indent=1),
                         encoding="utf-8")
    if not raw:
        logfn("  nothing pulled — not sending an empty report")
        return 1

    days = shown_days(day)
    per_day = [(d, {o: day_row(r, DAYS[(d.weekday() + 1) % 7]) for o, r in raw.items()})
               for d in days]
    week = {o: sum_rows([b[o] for _, b in per_day]) for o in raw}
    blocks = [(f"{d:%A} {d.month}/{d.day}", b) for d, b in per_day]
    blocks.append(("WEEKLY TOTALS", week))
    reds = red_list(per_day[-1][1])
    week_reds = red_list(week)

    # The Sheet copy (ARS Management 2.0 -> 'Daily EOD AppStream'). A Sheets
    # hiccup must not cost Camila the email, so it is caught and the run exits 1.
    sheet_ok, link = True, ""
    if not dry_run:
        from automations.daily_eod_appstream import sheet
        monday = days[0]
        by_day = {d: b for d, b in per_day}
        six = [by_day.get(monday + dt.timedelta(days=i)) for i in range(6)]
        try:
            link = sheet.write_week(monday, six, week, pct=pct, whole_pct=whole_pct,
                                    sum_rows=sum_rows, green_at=GREEN_AT,
                                    tab=tab or sheet.TAB, logfn=logfn)
        except Exception as exc:                          # noqa: BLE001
            sheet_ok = False
            logfn(f"  sheet: FAILED {type(exc).__name__}: {exc}")

    # ONE mail, separate boxes (Eve 10/13: "en un mismo mail, pero cuadros
    # separados"): weekly-total reds on top (Camila 10/12), the day's reds, the
    # table, then the scorecards board link (Eve 10/19).
    RED = "#b00000"
    # Said in the mail itself (Eve 10/28): which days it covers, and that
    # earlier days (and today's late entries) refresh each run.
    table = ('<p style="font-size:12px;margin:0 0 8px">This mail covers '
             f'Monday through {day:%A} {day.month}/{day.day}. Every mail re-pulls the whole week, '
             'so anything entered late shows up corrected in the next one.</p>'
             + table_html(blocks) + gaps_html(gaps))
    if link:
        table += (f'<p style="font-size:12px;margin-top:12px">Every week, in the Sheet: '
                  f'<a href="{link}">ARS Management 2.0 → Daily EOD AppStream</a></p>')
    body = (box_html(f"Offices in red — weekly total, {week_when(day)} ({len(week_reds)})",
                     red_items_html(week_reds), RED)
            + box_html(f"Offices in red — {day:%A} {day.month}/{day.day} ({len(reds)})",
                       red_items_html(reds), RED)
            + box_html("Full report", table)
            + box_html("Interview quality — 1st Round Scorecards", scorecards_html(), "#1f3b6b"))
    (OUT_DIR / f"preview_{day.isoformat()}.html").write_text(
        f"<html><body>{body}</body></html>", encoding="utf-8")
    size = len(body.encode("utf-8"))
    logfn(f"  html {size // 1000} KB"
          + ("" if size < MAX_HTML_BYTES else
             f" — OVER Gmail's {MAX_HTML_BYTES // 1000} KB clip: the mail will be cut"))
    logfn(f"  report day {day}: red {', '.join(f'{o} {whole_pct(p)}%' for o, p in reds) or 'none'}")
    logfn(f"  weekly total: red {', '.join(f'{o} {whole_pct(p)}%' for o, p in week_reds) or 'none'}")
    for g in gaps:
        logfn(f"  gap: {g}")

    if not email:
        logfn("  --no-email: not sending")
        return 0 if sheet_ok else 1
    to = PROD_TO if production else TEST_TO
    res = report_email.send_boards(
        subject=f"Daily EOD AppStream — {day:%A} {day.month}/{day.day}",
        to=to, title="DAILY EOD APPSTREAM", blocks=[], intro_html=body,
        dry_run=dry_run, preview_dir=OUT_DIR, logfn=logfn)
    sent = res.get("ok", dry_run)
    return 0 if (sent and sheet_ok) else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date", help="REPORT day YYYY-MM-DD (default: today CT)")
    ap.add_argument("--dry-run", action="store_true", help="build the preview, send nothing")
    ap.add_argument("--production", action="store_true", help="send to Camila")
    ap.add_argument("--from-cache", help="reuse a raw_<date>.json instead of pulling")
    ap.add_argument("--no-email", action="store_true", help="write the Sheet only")
    ap.add_argument("--tab", help="write a different tab (e.g. a SANDBOX copy)")
    ap.add_argument("--scheduled", action="store_true",
                    help="the launchd pass: run only if it is SEND_HOUR in SEND_TZ")
    a = ap.parse_args(argv)
    if a.scheduled:
        from zoneinfo import ZoneInfo
        now = dt.datetime.now(ZoneInfo(SEND_TZ))
        if now.hour != SEND_HOUR:
            print(f"  {now:%H:%M} in {SEND_TZ}, not {SEND_HOUR}:00 — nothing to do")
            return 0
    if a.date:
        day = dt.date.fromisoformat(a.date)
    else:
        from zoneinfo import ZoneInfo
        day = report_day_for(dt.datetime.now(ZoneInfo("America/Chicago")).date())
    return build_and_send(day, production=a.production, dry_run=a.dry_run,
                          from_cache=Path(a.from_cache) if a.from_cache else None,
                          email=not a.no_email, tab=a.tab)


if __name__ == "__main__":
    raise SystemExit(main())
