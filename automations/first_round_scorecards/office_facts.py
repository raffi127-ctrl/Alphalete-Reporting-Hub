"""Each office's grading facts, from Camila's office sheet ("LUCY SCORECARDS").

Camila, 2026-12-16 (via Megan: "so that we can provide grading per office and
not just have a general for all"): one row per office with whether the 1st
round goes over the PAY, the SCHEDULE it gives, which script it uses and
where the office is. grade.build() lays these on top of the office's script:

  pay NO        -> pay isn't graded (like the offices whose script saves it
                   for the 2nd round), and quoting any number is off script.
  schedule      -> used when the office is graded on the standard 40 hours +
                   Saturdays line; an office whose own script spells out its
                   hours keeps its script's line.
  city          -> fills the commute line ("we are located in (CITY)").

Only these columns are kept. The sheet's NOTES column is never read (it holds
things grading must never use, like age limits).

office_facts.json is the snapshot the grader reads; the sheet's link is not in
this public repo. To pick up Camila's edits:
  python -m automations.first_round_scorecards.office_facts --refresh <sheet link>
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path
from typing import Dict, Optional

PATH = Path(__file__).with_name("office_facts.json")
# the sheet's spelling -> the grader's office (grade.OFFICES key)
NAMES = {"Joseph Logan": "Joe Logan", "Omar Mohammed": "Omar Mohammad",
         "Jose Velazquez": "José Velazquez", "Oren Shesab/Jean": "Oren Shezab",
         "Kareen Sultan": "Kareem Sultan"}
CITIES = {"Southfield, Detroit": "Southfield", "Lubbok": "Lubbock",
          "Golden River": "Gold River", "Kansas": "Kansas City"}
COLUMNS = ("OFFICE OWNER", "SCRIPT", "CITY", "Goes over PAY", "Goes over SCHEDULE")


def load() -> Dict[str, Dict]:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def standard(raw: str) -> bool:
    """'PLUS 40 HS' = the standard 40 hours + Saturdays line."""
    return (raw or "").strip().upper().startswith("PLUS 40")


def refresh(link: str) -> int:
    """Re-read the sheet (by its header names, never column letters) and keep
    each office's script sentence for its hours unless Camila changed them."""
    sid = re.search(r"/d/([A-Za-z0-9_-]+)", link)
    url = f"https://docs.google.com/spreadsheets/d/{sid.group(1) if sid else link}/export?format=csv"
    import requests          # urllib has no CA bundle on some Macs (Slack downloads, 12/11)
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8"))))
    rows = [{k.strip(): (v or "").strip() for k, v in row.items() if k} for row in rows]
    if not rows or any(c not in rows[0] for c in COLUMNS):
        raise SystemExit(f"office sheet: missing a column, need {', '.join(COLUMNS)}")
    old, new, changed = load(), {}, []
    for row in rows:
        owner = row["OFFICE OWNER"]
        if not owner:
            continue
        key = NAMES.get(owner, owner)
        was: Optional[Dict] = old.get(key)
        raw = row["Goes over SCHEDULE"]
        line = (was or {}).get("schedule") if (was or {}).get("schedule_raw") == raw else None
        if not standard(raw) and line is None:
            line = f"The schedule is {raw}."
            changed.append(f"{key}: hours changed to {raw!r} -- check the sentence in office_facts.json")
        new[key] = {"city": CITIES.get(row["CITY"], row["CITY"]),
                    "pay": row["Goes over PAY"].upper().startswith("YES"),
                    "schedule": None if standard(raw) else line,
                    "schedule_raw": raw, "script_raw": row["SCRIPT"]}
        if was and was.get("pay") != new[key]["pay"]:
            changed.append(f"{key}: pay {'YES' if new[key]['pay'] else 'NO'}")
    PATH.write_text(json.dumps(new, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                    encoding="utf-8")
    for c in changed:
        print(c)
    print(f"office facts: {len(new)} offices")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="first_round_scorecards.office_facts")
    ap.add_argument("--refresh", metavar="SHEET_LINK", help="re-read Camila's office sheet")
    args = ap.parse_args(argv)
    if args.refresh:
        return refresh(args.refresh)
    json.dump(load(), sys.stdout, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
