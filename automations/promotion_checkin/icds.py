"""The ICD dropdown for the org card — every ICD office in our org.

Source of truth is the recruiting report's office maps — the AT&T one
(`automations/recruiting_report/office-mapping.json`) AND the NDS one
(`office-mapping-nds-program.json`), the same lists that decide which ICD tabs
the weekly Focus Reports fill. Both, because an NDS-only office (Drew Tepper)
is on no AT&T map: with the AT&T map alone his office wasn't in the dropdown
and he couldn't log his Level 1s (Drew, 2026-12-21). `confirmed` +
`sales_only` are our live offices; `skip` is shut-down offices and the
workbook's non-office tabs, so they never reach the dropdown. Reading the file
(instead of a list typed here) means an office that joins or shuts down shows
up/disappears on its own — nothing to maintain in two places.
[[feedback_alias_list]] [[feedback_no_hardcoded_columns]]

LABEL vs VALUE. The label is what the Hub calls the ICD ("Tre Mitchell",
"JR Young") — the name a leader will recognise. The value is what goes in the
recognition sheet's Owner column. They are the same string except where the
sheet already uses something else: Raf's rows are "Rafael Hidalgo" (what the
#alphalete-lvl1-chat card writes), so the two cards can never log the same
office under two spellings.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import List, Tuple

from . import config as C

_MAPS_DIR = Path(__file__).resolve().parents[1] / "recruiting_report"
_MAPS = [_MAPS_DIR / "office-mapping.json",              # AT&T Focus Report
         _MAPS_DIR / "office-mapping-nds-program.json"]  # NDS Focus Report
# "(Vz)" / "(BOX)" / "(NDS)" / " - NDS" on a tab name is the campaign, not part
# of a name ("Drew Tepper - NDS" -> "Drew Tepper").
_TAG = re.compile(r"\s*(\([^)]*\)|-\s*(NDS|B2B|BOX|Retail|JE|Frontier|Vz))\s*$",
                  re.IGNORECASE)

# Tab name -> the Owner string the recognition sheet already uses for them.
_SHEET_OWNER = {"raf hidalgo": C.OWNER}

_cache: List[Tuple[str, str]] = []


def _clean(tab: str) -> str:
    from automations.shared.name_case import titlecase_name
    return titlecase_name(_TAG.sub("", (tab or "").strip()).strip())


def icd_choices(force: bool = False) -> List[Tuple[str, str]]:
    """[(label, owner-value)] for every ICD in our org, A-Z.

    PROMO_ICDS overrides it with a comma-separated list (testing / a sandbox
    run that shouldn't offer the real roster).
    """
    global _cache
    if _cache and not force:
        return _cache
    override = os.environ.get("PROMO_ICDS", "").strip()
    if override:
        names = [n.strip() for n in override.split(",") if n.strip()]
        _cache = [(n, n) for n in names]
        return _cache

    entries = []
    for path in _MAPS:
        if not path.exists():
            continue
        data = json.loads(path.read_text())
        entries += list(data.get("confirmed") or []) + list(data.get("sales_only") or [])
    seen, out = set(), []
    for entry in entries:
        label = _clean(entry.get("sheet_tab", ""))
        if not label:
            continue
        value = _SHEET_OWNER.get(label.lower(), label)
        if value.lower() in seen:
            continue
        seen.add(value.lower())
        out.append((label, value))
    out.sort(key=lambda p: p[0].lower())
    _cache = out
    return out


def owner_values() -> set:
    """Every Owner string the org card can write — what the org card's
    'Remove a mistake' is allowed to clear."""
    return {v for (_lbl, v) in icd_choices()}
