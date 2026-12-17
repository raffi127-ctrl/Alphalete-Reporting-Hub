"""Keep a tab on a second workbook an exact copy of a tab on ours.

WHY (Megan 2026-12-17, Raf's ask in Slack): Raf wants Sahil's numbers on a
sheet of their own ("Sahils Cancels") so other people can be given access
without seeing everything on the Captainship Metrics Report. Megan: "I want our
sheet and this sheet to both be written the same", history included.

HOW: the report fills OUR tab exactly as before, then calls after_fill(), which
copies the whole tab onto the other workbook. Nothing is filled twice, so the
two can never disagree.

Each copy is a fresh copyTo of the source tab: values, colors, column widths,
conditional formatting, collapsed row groups, tab color — everything Google
copies. The new copy is swapped in where the old one sat in ONE batchUpdate
(delete old + rename new + same position), so a reader never sees the tab
missing. The tab's own link (#gid=...) changes each time; the spreadsheet link
does not.

RENAME / MOVE FREELY: the shared sheet remembers which tab is each copy
(a hidden developer-metadata note per mirror, holding the tab's id), so a
person can rename or reorder those tabs and the next copy keeps their name and
place. The name in MIRRORS is only used the first time (or if the tab was
deleted).

Only the tabs listed in MIRRORS are copied, and only from the REAL workbook: a
--sandbox or --dry-run fill never touches the shared sheet.

Backfill / repair by hand (copies every mirrored tab now, no Tableau):
    python -m automations.shared.tab_mirror
    python -m automations.shared.tab_mirror --dry-run
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from typing import Callable, Iterable, List

# "Captainship Metrics Report - Cancel/Activation Rate" — where the reports write.
CAPTAINSHIP_METRICS = "1P95BxzlmLKkuvcL0gqjD9EfEHPLniGN-m4eE9UsPe_E"
# "Sahil Multani - Lucy Metrics" — his own office (M Coast), filled by his
# #mcoast-sales metrics run (office_metrics key 'sahil', Lucy 4).
SAHIL_OFFICE = "1F3pgU6-ITGh4Z5Vq9hcKyOGtCd5D6gejd2uk52jEzpI"
# "Sahils Cancels" — Raf's sheet for Sahil's people (Raf owns it).
SAHIL_SHARED = "1laMmSBpQa6kn0aoYc4ctNwwHMkmjvygx17eYGsAQdHM"


@dataclass(frozen=True)
class Mirror:
    src_sheet: str
    tab: str           # title on OUR workbook
    dst_sheet: str
    dst_tab: str = ""  # title on the other one; blank = same as `tab`

    @property
    def dst_title(self) -> str:
        return self.dst_tab or self.tab


# Add a line here to copy another tab. Order = tab order on a first copy.
MIRRORS: List[Mirror] = [
    # Names Megan gave them on the shared sheet (2026-12-17).
    Mirror(CAPTAINSHIP_METRICS, "Cancel Rate - Sahil (ATT Fiber)", SAHIL_SHARED,
           "Captainship Cancel Rate - Sahil (ATT Fiber)"),
    Mirror(CAPTAINSHIP_METRICS, "Activation Rate - Sahil (ATT Fiber)", SAHIL_SHARED,
           "Captainship Activation Rate - Sahil (ATT Fiber)"),
    Mirror(CAPTAINSHIP_METRICS, "Activation by Rep - Sahil (ATT Fiber)", SAHIL_SHARED,
           "Captainship Activation by Rep - Sahil (ATT Fiber)"),
    # His own office only (Megan 2026-12-17: "a tab that is just Sahil's
    # personal office"). Renamed: "Lucy ..." means nothing on Raf's sheet.
    Mirror(SAHIL_OFFICE, "Lucy New INT Churn", SAHIL_SHARED,
           "Sahil's Office - New INT Churn"),
    Mirror(SAHIL_OFFICE, "Lucy Wireless Churn", SAHIL_SHARED,
           "Sahil's Office - Wireless Churn"),
    Mirror(SAHIL_OFFICE, "Lucy New INT ABP%", SAHIL_SHARED,
           "Sahil's Office - New INT ABP%"),
]

COPY_PREFIX = "Copy of "   # what copyTo names the new tab
META_PREFIX = "tab_mirror:"   # developer-metadata key: META_PREFIX + src id + ':' + tab


def _meta_key(m: Mirror) -> str:
    return f"{META_PREFIX}{m.src_sheet}:{m.tab}"


def mirrors_for(src_sheet: str, tabs: Iterable[str]) -> List[Mirror]:
    want = set(tabs)
    return [m for m in MIRRORS if m.src_sheet == src_sheet and m.tab in want]


def _tabs(book) -> tuple:
    """([{sheetId, title, index}], {metadataKey: {metadataId, metadataValue}}),
    read fresh (the book handle caches lookups)."""
    from automations.recruiting_report.fill import _retry
    meta = _retry(book.fetch_sheet_metadata, {"fields": (
        "sheets.properties(sheetId,title,index),"
        "developerMetadata(metadataId,metadataKey,metadataValue)")})
    notes = {d.get("metadataKey"): d for d in meta.get("developerMetadata", [])
             if str(d.get("metadataKey", "")).startswith(META_PREFIX)}
    return [s["properties"] for s in meta.get("sheets", [])], notes


def _is_leftover(title: str, tab: str) -> bool:
    """A copy a killed run left behind: 'Copy of <tab>' or 'Copy of <tab> 2'."""
    head = COPY_PREFIX + tab
    return title == head or (title.startswith(head + " ")
                             and title[len(head) + 1:].isdigit())


def mirror_tab(m: Mirror, *, logfn: Callable = print) -> str:
    """Copy one tab across. Returns 'created' or 'replaced'."""
    from automations.recruiting_report.fill import _retry, open_by_key
    src_book = open_by_key(m.src_sheet)
    dst_book = open_by_key(m.dst_sheet)
    src_ws = src_book.worksheet(m.tab)

    tabs, notes = _tabs(dst_book)
    note = notes.get(_meta_key(m))
    remembered = str((note or {}).get("metadataValue", ""))
    # The tab we copied last time (whatever it's called now), else by name.
    old = (next((t for t in tabs if str(t["sheetId"]) == remembered), None)
           or next((t for t in tabs if t["title"] == m.dst_title), None))
    leftovers = [t for t in tabs if _is_leftover(t["title"], m.tab)
                 and (old is None or t["sheetId"] != old["sheetId"])]
    title = old["title"] if old is not None else m.dst_title

    new_id = _retry(src_ws.copy_to, m.dst_sheet)["sheetId"]
    try:
        reqs = [{"deleteSheet": {"sheetId": t["sheetId"]}} for t in leftovers]
        props = {"sheetId": new_id, "title": title}
        fields = "title"
        if old is not None:
            reqs.append({"deleteSheet": {"sheetId": old["sheetId"]}})
            props["index"] = old["index"]
            fields = "title,index"
        reqs.append({"updateSheetProperties": {"properties": props,
                                               "fields": fields}})
        if note is not None:
            reqs.append({"updateDeveloperMetadata": {
                "dataFilters": [{"developerMetadataLookup": {
                    "metadataId": note["metadataId"]}}],
                "developerMetadata": {"metadataValue": str(new_id)},
                "fields": "metadataValue"}})
        else:
            reqs.append({"createDeveloperMetadata": {"developerMetadata": {
                "metadataKey": _meta_key(m), "metadataValue": str(new_id),
                "location": {"spreadsheet": True}, "visibility": "DOCUMENT"}}})
        _retry(dst_book.batch_update, {"requests": reqs})
    except Exception:
        # The swap is one batchUpdate, so on failure the old tab is untouched;
        # only the fresh copy needs clearing away.
        try:
            _retry(dst_book.batch_update,
                   {"requests": [{"deleteSheet": {"sheetId": new_id}}]})
        except Exception:  # noqa: BLE001 — the next run's leftover sweep gets it
            pass
        raise
    # Drop the cached title -> worksheet lookup so a later call in this
    # process can't resolve the deleted tab.
    getattr(dst_book, "_memo_ws", {}).pop(title, None)
    how = "replaced" if old is not None else "created"
    logfn(f"  mirror: {title!r} {how} on the shared sheet "
          f"(https://docs.google.com/spreadsheets/d/{m.dst_sheet}/edit"
          f"#gid={new_id})")
    return how


def after_fill(src_sheet: str, tabs: Iterable[str], *, dry_run: bool = False,
               logfn: Callable = print) -> List[str]:
    """Copy every tab in `tabs` that has a mirror. Call it AFTER the fill.

    Returns the tabs whose copy FAILED (empty = all good, or nothing to copy).
    One failure never stops the others. The caller decides what a failure
    means for its exit code: the shared sheet is then a day behind ours."""
    todo = mirrors_for(src_sheet, tabs)
    failed: List[str] = []
    for m in todo:
        if dry_run:
            logfn(f"  mirror (dry-run): would copy {m.tab!r} to the shared "
                  f"sheet as {m.dst_title!r}")
            continue
        try:
            mirror_tab(m, logfn=logfn)
        except Exception as e:  # noqa: BLE001
            logfn(f"  ⚠ mirror: copying {m.tab!r} to the shared sheet FAILED — "
                  f"{type(e).__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}")
            failed.append(m.tab)
    return failed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="tab_mirror", description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="say what would be copied")
    args = ap.parse_args(argv)
    by_src: dict = {}
    for m in MIRRORS:
        by_src.setdefault(m.src_sheet, []).append(m.tab)
    failed: List[str] = []
    for src, tabs in by_src.items():
        failed += after_fill(src, tabs, dry_run=args.dry_run)
    if failed:
        print(f"=== INCOMPLETE — not copied: {failed} ===")
        return 1
    print("=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
