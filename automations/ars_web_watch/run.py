"""ARS -> web watch: tells Eve the day an office starts logging interviews ONLY
in Camila's web (ARS Interview Tracker) and stops filling its ARS REPORT tab.

WHY (Eve 2026-11-20): the ARS REPORT workbooks are being phased out in favour
of Camila's Apps Script web. Several Hub reports still read ARS (Sales Board
stars, Below the Mark, Call List to 2nd, ad scorecards, Raf's All in One). On
11/20 every office was still filling ARS (7 were filling BOTH), so nothing was
missing yet. The day one office goes web-only, those reports quietly lose its
rows — this is the alarm for that day.

READ-ONLY. Reads the five ARS REPORT workbooks (tab per office, column
"Date 1st Rd") and the web's data Sheet (tab Interviews, columns "office" +
"Date 1st Rd"). Writes nothing to either.

RULE: an office is "web-only" when, over the last WINDOW_DAYS days, the web has
at least MIN_WEB rows for it and its ARS tab has zero. Offices with no ARS tab
in the five workbooks are listed apart (they come from other sheets), never
alerted.

SECOND CHECK (Eve 2026-12-04): the weekly boxes of ARS Management 2.0 ->
'Interviewers Retention (Interviewer)' are typed by hand. The last one was the
week of 10/25; nobody noticed for five weeks while Call List to 2nd Round and
Below the Mark posted "no activity". This watch only looked at the per-office
ARS REPORT tabs, so it never saw it. Now: when that tab's newest box is more
than STALE_DAYS old, Eve gets a DM (once, and again when it is filled).

FROM 12/8 (Camila: "switch 100% to the web"): every office is web-only on
purpose and the Hub reads the web from 11/30 on (automations/shared/
ars_web_rows.py), so both checks above are retired. What can break now is the
WEB going quiet: the watch tells Eve when an office that logged at least
MIN_WEB 1st rounds in the 2 weeks before has logged NONE in its last
QUIET_DAYS workdays (closed? moved? stopped logging?). Same DM, same rule:
only when that list changes.

Posts ONLY when the list changes, to Eve's DM (in Spanish — it is for her, not
a channel). `--dry-run` prints and posts nothing.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import unicodedata
from pathlib import Path

WEB_SHEET = "1hdsOTlu-HLVjybwOzDPVg07EgvXTHZfQhgsTTu7q8mY"   # ARS Interview Tracker - data
WEB_TAB = "Interviews"
WINDOW_DAYS = 5
MIN_WEB = 3
# The weekly box for a week lands the Monday after it closes: a box for the week
# that started 16 days ago should be there by now (a 2-day grace on top).
STALE_DAYS = 16
MGMT_SHEET = "1l4Q0SreuddKZrgXwb9MytF-EdPZH-H1hLsa69epq-n8"   # ARS Management 2.0
MGMT_TAB = "Interviewers Retention (Interviewer)"
EVE = "U088E2KJEV8"   # resources/owner-slack-ids.md
STATE = Path(__file__).resolve().parents[2] / "output" / "ars_web_watch" / "last.json"


def slug(name: str) -> str:
    """'Nicolás Luján' and the web id 'nicolas-lujan' -> 'nicolas-lujan'."""
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def parse_date(value):
    raw = str(value or "").strip()
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%m-%d-%Y", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(raw[:10] if fmt == "%Y-%m-%d" else raw, fmt).date()
        except ValueError:
            continue
    return None


def count_recent(grid: list, office_col, date_col: str, start: dt.date, end: dt.date) -> dict:
    """{office_slug: rows dated start..end}. `office_col` is a header name, or
    a fixed office slug when the whole grid is one office's ARS tab."""
    if not grid:
        return {}
    head = [str(h).strip().lower() for h in grid[0]]
    if date_col.lower() not in head:
        return {}
    di = head.index(date_col.lower())
    oi = head.index(office_col.lower()) if office_col.lower() in head else None
    out: dict = {}
    if oi is None:
        out[slug(office_col)] = 0
    for row in grid[1:]:
        d = parse_date(row[di]) if len(row) > di else None
        if not d or not (start <= d <= end):
            continue
        key = slug(row[oi]) if oi is not None and len(row) > oi else slug(office_col)
        if key:
            out[key] = out.get(key, 0) + 1
    return out


def classify(web: dict, ars: dict, min_web: int = MIN_WEB) -> tuple:
    """-> (web_only, no_ars_tab). `ars` holds every ARS tab (0 = tab exists,
    nothing recent)."""
    web_only, no_tab = [], []
    for office, n in sorted(web.items()):
        if n < min_web:
            continue
        if office not in ars:
            no_tab.append(office)
        elif ars[office] == 0:
            web_only.append(office)
    return web_only, no_tab


def newest_box(values: list, today: dt.date):
    """Start (Sunday) of the newest weekly box on MGMT_TAB, or None."""
    from automations.first_to_second_below_mark import source as src
    for wk in src.parse_blocks(values):                 # newest first
        try:
            m, d = (int(x) for x in wk.label.split("/")[:2])
        except ValueError:
            continue
        y = today.year if (m, d) <= (today.month, today.day) else today.year - 1
        return dt.date(y, m, d)
    return None


def stale_message(newest, today: dt.date) -> str:
    if newest is None or (today - newest).days > STALE_DAYS:
        when = f"la última es la semana del {newest:%m/%d}" if newest else "no tiene ninguna"
        return (f"⚠️ ARS → web: nadie está cargando las cajas semanales de "
                f"'{MGMT_TAB}' (ARS Management 2.0): {when}. ¿Se mudó a la web de Camila? "
                "Los reportes ya no dependen de esa pestaña para la lista de oficinas; "
                "solo los goals de Below the Mark y las semanas viejas de '2nd Rd Retention' "
                "salen de ahí.")
    return ""


def read_all(start: dt.date, end: dt.date) -> tuple:
    from automations.recruiting_report.fill import open_by_key
    from automations.icd_sales_board.ars import WORKBOOKS

    ars: dict = {}
    for sid, _label, _letters in WORKBOOKS:
        sh = open_by_key(sid)
        tabs = [w.title for w in sh.worksheets()]
        # no row cap: Raf's tab passed 8,000 rows and read as "web-only" (2026-12-04)
        got = sh.values_batch_get([f"'{t}'!A1:Z" for t in tabs]).get("valueRanges", [])
        for t, vr in zip(tabs, got):
            ars.update(count_recent(vr.get("values", []), t, "Date 1st Rd", start, end))
    grid = open_by_key(WEB_SHEET).worksheet(WEB_TAB).get_all_values()
    web = count_recent(grid, "office", "Date 1st Rd", start, end)
    return web, ars


def message(web_only: list, web: dict, start: dt.date, end: dt.date) -> str:
    rng = f"{start:%m/%d}–{end:%m/%d}"
    if not web_only:
        return f"✅ ARS → web: todas las oficinas volvieron a anotar en los ARS ({rng})."
    lines = [f"⚠️ ARS → web: estas oficinas anotan SOLO en la web de Camila ({rng}). "
             "Los reportes del Hub que leen ARS (estrellas del Sales Board, Below the Mark, "
             "Call List, scorecards de anuncios) ya no tienen sus entrevistas:"]
    lines += [f"• {o} — {web[o]} en la web, 0 en ARS" for o in web_only]
    return "\n".join(lines)


# Offices the ARS team does NOT cover (Camila's "Cobertura de Oficinas" list,
# 12/8): quiet on the web on purpose, never alerted.
NOT_COVERED = {"david-robinson", "mercy-ohiokhai", "jacob-dover", "justin-fermin",
               "andre-burton", "tre-mitchell"}
# Recruiting paused on purpose: first day, last day. Never alerted during the
# break; still empty QUIET_DAYS workdays after it -> alerted (did not resume).
BREAKS = {"nii-teiko": ("2026-12-22", "2027-01-10")}   # Eve 12/31
QUIET_DAYS = 3          # workdays (Mon-Fri) with no 1st round on the web
BEFORE_DAYS = 14        # ...after logging >= MIN_WEB in the 14 days before


def workdays_back(end: dt.date, n: int) -> dt.date:
    """The first of the last `n` Mon-Fri days ending at `end`."""
    d, left = end, n
    while True:
        if d.weekday() < 5:
            left -= 1
            if left == 0:
                return d
        d -= dt.timedelta(days=1)


def quiet_offices(grid: list, end: dt.date, quiet: int = QUIET_DAYS,
                  before: int = BEFORE_DAYS, min_web: int = MIN_WEB) -> list:
    """Offices that went quiet on the web: >= min_web rows in the `before`
    days before the quiet window, 0 in the last `quiet` workdays up to `end`."""
    q0 = workdays_back(end, quiet)
    recent = count_recent(grid, "office", "Date 1st Rd", q0, end)
    prior = count_recent(grid, "office", "Date 1st Rd",
                         q0 - dt.timedelta(days=before), q0 - dt.timedelta(days=1))
    out = {o for o, n in prior.items()
           if n >= min_web and not recent.get(o) and o not in NOT_COVERED}
    for o, (first, last) in BREAKS.items():
        if end < dt.date.fromisoformat(first):
            continue
        out.discard(o)
        if q0 > dt.date.fromisoformat(last) and not recent.get(o):
            out.add(o)
    return sorted(out)


def came_back(grid: list, last_quiet: list, end: dt.date, quiet: int = QUIET_DAYS) -> list:
    """Offices of the last alert that are really logging again. One can also
    leave the list by being on a BREAK or by ageing out of BEFORE_DAYS."""
    recent = count_recent(grid, "office", "Date 1st Rd", workdays_back(end, quiet), end)
    return [o for o in last_quiet if recent.get(o)]


def quiet_message(quiet: list, end: dt.date) -> str:
    if not quiet:
        return "✅ Web ARS: todas las oficinas volvieron a cargar entrevistas."
    lines = [f"⚠️ Web ARS: estas oficinas no cargaron ninguna 1ra ronda en la web de Camila "
             f"en los últimos {QUIET_DAYS} días hábiles (hasta {end:%m/%d}). Los reportes del "
             "Hub las van a mostrar en cero. ¿Cerró, se pausó o se olvidaron de cargar?"]
    lines += [f"• {o}" for o in quiet]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="print only, post nothing")
    ap.add_argument("--post-to", default=EVE, help="Slack channel/DM id (default: Eve)")
    a = ap.parse_args(argv)

    from automations.recruiting_report.fill import open_by_key
    end = dt.date.today() - dt.timedelta(days=1)
    grid = open_by_key(WEB_SHEET).worksheet(WEB_TAB).get_all_values()
    quiet = quiet_offices(grid, end)
    print(f"quiet on the web (last {QUIET_DAYS} workdays to {end}): {quiet or 'none'}")

    last = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if sorted(quiet) == sorted(last.get("quiet", [])):
        print("no change since last run -> no post")
        return 0
    if not quiet and "quiet" not in last:
        print("first run of the web check, nothing quiet -> no post")
        if not a.dry_run:
            _save(quiet)
        return 0
    if not quiet and not came_back(grid, last.get("quiet", []), end):
        print("list is empty but nobody came back (paused / aged out) -> no post")
        if not a.dry_run:
            _save(quiet)
        return 0
    text = quiet_message(quiet, end)
    if a.dry_run:
        print("[dry-run] would post:\n" + text)
        return 0
    from automations.shared import slack_metrics_post as smp
    smp._client().chat_postMessage(channel=a.post_to, text=text)
    _save(quiet)
    print("posted to", a.post_to)
    return 0


def _save(quiet: list) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"quiet": quiet, "on": str(dt.date.today())}), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
