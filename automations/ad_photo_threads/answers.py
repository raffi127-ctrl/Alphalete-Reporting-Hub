"""The ads people gave for 1st rounds nobody could place, off a private tab.

Eve 12/11: these lists name applicants and this repo is public, so they live in
the "No Ad Answers" tab of AUTOMATION MASTER (the hub's own workbook), never in
the code. To answer a no-ad name, add a row there -- no push needed:

  Date (YYYY-MM-DD) | Name in the sheet | Ad | Same person as | Not this ad | Note

  Ad              -> config.NO_AD_ANSWERS        (wins over every lookup)
  Same person as  -> config.NO_AD_SAME_PERSON    (already posted, other name)
  Not this ad     -> config.APPSTREAM_AD_REJECTED (any text: AppStream is wrong)

The three stay empty in config.py and are filled once per process, by the first
collect.build that opens the real sheet. The last good copy is kept under
output/ (gitignored) for a night when Sheets doesn't answer; with neither, it
raises: going on without the answers would take placed people off their ads.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List

from automations.ad_photo_threads import config

BOOK_ID = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"   # AUTOMATION MASTER
TAB = "No Ad Answers"
HEADERS = ["Date", "Name in the sheet", "Ad", "Same person as", "Not this ad", "Note"]
CACHE = Path(__file__).resolve().parents[2] / "output" / "ad_photo_threads" / "no_ad_answers.json"
_done = False


def parse(values: List[List[str]]) -> Dict[str, object]:
    """The tab's rows as the three config tables. Columns by header."""
    head = [h.strip() for h in (values[0] if values else [])]
    missing = [h for h in HEADERS[:5] if h not in head]
    if missing:
        raise ValueError(f"{TAB}: no column {', '.join(missing)}")
    at = {h: head.index(h) for h in HEADERS[:5]}
    out = {"answers": {}, "same": {}, "rejected": []}
    for n, row in enumerate(values[1:], start=2):
        d, name, ad, same, no = ((row[at[h]] if at[h] < len(row) else "").strip()
                                 for h in HEADERS[:5])
        if not d and not name:
            continue
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) or not name:
            print(f"  {TAB} row {n} skipped: needs a YYYY-MM-DD date and a name")
            continue
        key = f"{d}|{name.lower()}"
        if ad:
            out["answers"][key] = ad
        if same:
            out["same"][key] = same
        if no:
            out["rejected"].append(key)
    if not out["answers"]:
        raise ValueError(f"{TAB}: read no answers")
    return out


def _read() -> Dict[str, object]:
    from automations.recruiting_report.fill import _retry, open_by_key
    return parse(_retry(open_by_key(BOOK_ID).worksheet(TAB).get_all_values))


def ensure() -> None:
    """Fill the config tables, once per process."""
    global _done
    if _done:
        return
    try:
        got = _read()
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(got, ensure_ascii=False), encoding="utf-8")
        tmp.replace(CACHE)
    except Exception as e:                        # noqa: BLE001 -- the last good copy
        if not CACHE.exists():
            raise
        print(f"  {TAB} not read ({type(e).__name__}: {str(e)[:120]}): using the last copy")
        got = json.loads(CACHE.read_text(encoding="utf-8"))
    config.NO_AD_ANSWERS.update(got["answers"])
    config.NO_AD_SAME_PERSON.update(got["same"])
    config.APPSTREAM_AD_REJECTED.update(got["rejected"])
    print(f"  no-ad answers: {len(got['answers'])} read")
    _done = True
