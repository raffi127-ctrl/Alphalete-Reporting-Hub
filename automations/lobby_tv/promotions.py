"""Lobby TV: "This week's promotions", made fresh every Tuesday morning on Lucy 6.

Owners enter their promotions on Monday, on the week's tab of the Alphalete Recognition
sheet. Tuesday, before the lobby opens, this reads that tab, draws the video and swaps it
in, so the TV never carries last week's names past Monday (Megan, 2026-12-30). Nobody
entered = the screen comes out of the roll until next week.

    python -m automations.lobby_tv.promotions                 # make it and put it on the TV
    python -m automations.lobby_tv.promotions --dry-run       # make it, leave the TV alone
    python -m automations.lobby_tv.promotions --dry-run --week 12.20.26
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
import traceback
from difflib import SequenceMatcher
from pathlib import Path
from typing import List, Optional

from automations.lobby_tv import draw, run

REPORT, NAME = "lobby_tv_promotions", "Lobby TV Promotions"
VIDEO = "1b Promotions.mp4"          # name order: after Smart circle and the map


def nice_name(typed: str) -> str:
    """"JANE MCDOE " -> "Jane McDoe"; a name typed with its own capitals is left alone."""
    s = re.sub(r"\s+", " ", typed or "").strip().replace(" .", ".")
    s = re.sub(r'(?<=\w)["\u201c\u201d](?=\w)', "\u2019", s)
    shout = s.isupper() and len(s) > 3

    def word(m):
        w = m.group(0)
        if not (w.islower() or (w.isupper() and (shout or len(w) > 3))):
            return w
        w = w[:1].upper() + w[1:].lower()
        return "Mc" + w[2:].capitalize() if w.startswith("Mc") and len(w) > 4 else w
    return re.sub(r"[^\W\d_]+", word, s)


def title(recognition: str) -> str:
    """"LVL 2 leader" -> "Level 2 Leader"; "" when it isn't a promotion."""
    s = re.sub(r"\s+", " ", recognition or "").strip()
    m = re.match(r"(?:lvl|level)\.?\s*(\d+)", s, re.I)
    return f"Level {int(m.group(1))} Leader" if m else nice_name(s)


def _aliases() -> dict:
    try:
        from automations.focus_office_att.aliases import load_aliases
        return load_aliases()
    except Exception as e:           # noqa: BLE001: a name still matches by its spelling
        print(f"  couldn't read the ICD aliases: {str(e)[:120]}", flush=True)
        return {}


def find_office(owner: str, offices: list, aliases: dict) -> Optional[list]:
    """The office an owner's name belongs to, however it was typed: a nickname, a
    first name only, a typo. None when it could be nobody, or more than one."""
    words = lambda s: re.findall(r"[a-z]+", s.lower())
    typed = words(owner)
    if not typed:
        return None
    for names in ([o[0]] for o in offices):
        if words(names[0]) == typed:
            return next(o for o in offices if o[0] == names[0])
    for real, others in aliases.items():
        if any(words(a) == typed for a in [real, *others]):
            hit = [o for o in offices if any(words(o[0]) == words(a) for a in [real, *others])]
            if len(hit) == 1:
                return hit[0]
    near = lambda a, b: b.startswith(a) or SequenceMatcher(None, a, b).ratio() >= .8
    hits = [o for o in offices if all(any(near(t, w) for w in words(o[0])) for t in typed)]
    return hits[0] if len(hits) == 1 else None


def rows_from(values: List[list], offices: list, aliases: dict) -> List[dict]:
    """The promotions on a week's tab, highest level first, columns found by their headers."""
    need = ("rep", "trainer", "owner", "recognition")
    for i, line in enumerate(values):
        head = [str(c).strip().lower() for c in line]
        if all(n in head for n in need):
            break
    else:
        raise RuntimeError("the tab has no Rep / Trainer / Owner / Recognition headers")
    col = {n: head.index(n) for n in need}
    out, seen = [], set()
    for line in values[i + 1:]:
        cell = {n: str(line[c]).strip() if c < len(line) else "" for n, c in col.items()}
        rep, what = nice_name(cell["rep"]), title(cell["recognition"])
        if not rep or not what:      # an empty row, or a shout-out with no promotion on it
            continue
        if (rep.lower(), what) in seen:
            continue
        seen.add((rep.lower(), what))
        office = find_office(cell["owner"], offices, aliases)
        if office:
            where = f"{office[0]}\u2019s office, {office[1]}, {office[2]}"
        else:
            where = f"{nice_name(cell['owner'])}\u2019s office" if cell["owner"] else ""
            print(f"  no city for {cell['owner']!r}: add them to output/lobby_tv/offices.json", flush=True)
        level = re.match(r"Level (\d+)", what)
        out.append({"name": rep, "title": what, "big": what != "Level 1 Leader", "office": where,
                    "trainer": nice_name(cell["trainer"]), "_rank": -int(level.group(1)) if level else -99})
    out.sort(key=lambda r: r["_rank"])
    return [{k: v for k, v in r.items() if k != "_rank"} for r in out]


def read_week(tab: str) -> List[dict]:
    from automations.leaders_call.recognition_tab import RECOGNITION_SHEET_ID
    from automations.recruiting_report import fill
    sheet = fill._client().open_by_key(RECOGNITION_SHEET_ID)
    return rows_from(sheet.worksheet(tab).get_all_values(), draw.offices(), _aliases())


def update(tab: str) -> str:
    """Puts `tab`'s promotions on the TV. Returns the Hub status."""
    on_tv, was = run.HOME / "videos" / VIDEO, run._read("promotions.json").get("tab")
    try:
        rows = read_week(tab)
        if rows:
            secs = draw.video("promotions", on_tv, rows)
    except Exception:
        if was != tab:               # last week's names must not stay up as "this week's"
            on_tv.unlink(missing_ok=True)
        raise
    if not rows:
        on_tv.unlink(missing_ok=True)
    run._write("promotions.json", {"tab": tab, "count": len(rows), "at": dt.datetime.now().isoformat(timespec="minutes")})
    if not rows:
        print(f"{tab}: nobody entered a promotion, so the screen is out of the roll", flush=True)
        return "skipped"
    print(f"{tab}: {len(rows)} promotions on the lobby TV, {secs:.0f} seconds", flush=True)
    return "success"


def main(argv=None) -> int:
    from automations.leaders_call.recognition_tab import week_tab_name
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="make the video in output/lobby_tv/preview, leave the TV alone")
    ap.add_argument("--week", help="the tab to use, like 12.27.26 (default: the week that just ended)")
    ap.add_argument("--if-needed", action="store_true", help="do nothing when this week's is already up")
    a = ap.parse_args(argv)
    tab = a.week or week_tab_name()
    if a.dry_run:
        rows = read_week(tab)
        for r in rows:
            print("  " + " | ".join([r["name"], r["title"], r["office"], r["trainer"]]))
        if rows:
            out = run.HOME / "preview" / f"Promotions {tab}.mp4"
            print(f"{len(rows)} promotions, {draw.video('promotions', out, rows):.0f} seconds: {out}")
        else:
            print(f"{tab}: nobody entered a promotion")
        return 0
    done = run._read("promotions.json")
    if a.if_needed and done.get("tab") == tab and done.get("count"):
        return 0
    from automations.day_orchestrator import hub_publish
    row = hub_publish.publish_running(REPORT, NAME)
    try:
        status = update(tab)
    except Exception as e:           # noqa: BLE001
        traceback.print_exc()
        hub_publish.write_failure_reason(REPORT, f"{type(e).__name__}: {str(e)[:200]}")
        hub_publish.publish_done(REPORT, NAME, "failed", row)
        return 1
    hub_publish.publish_done(REPORT, NAME, status, row)
    return 0


if __name__ == "__main__":
    sys.exit(main())
