"""Who is owed a Charter upload, read off the week's D2D OBCL tab.

A person is owed one when they are on the Spectrum campaign and the tab says
they SHOWED ("Showed Up To CR"). Megan cares only about the people in class;
a no-show's ID is not in the batch anyway.

A person can sit in two charts of the same tab (the top "showed" chart and the
full cohort chart below it, Jacqueline Alvizo Morales 12/7 rows 6 and 42), with
different columns filled in each. The copies are merged by name: showed if any
copy says so, BG Status from whichever copy has one, and a box counts as ticked
if it is ticked on any copy.

Columns are found by header label in each chart (shared/obcl_charts), never by
position.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

from automations.shared import obcl_charts

COL_FIRST, COL_LAST = "Name", "Last Name"
COL_CAMPAIGN = "Campaign"
COL_STATUS = "Final Status"
COL_BG = "BG Status"
COL_EMAIL = "Email"
COL_ID_DONE = "ID Uploaded"
COL_BG_DONE = "BG Report Uploaded"


@dataclass
class Person:
    first: str
    last: str
    email: str = ""
    showed: bool = False
    bg_status: str = ""
    id_done: bool = False
    bg_done: bool = False

    @property
    def name(self) -> str:
        return f"{self.first} {self.last}"


def _cell(row: List[str], chart: Dict, label: str) -> str:
    col = obcl_charts.column(chart, label)
    if not col or col > len(row):
        return ""
    return obcl_charts.norm(row[col - 1])


def _key(first: str, last: str) -> str:
    return obcl_charts.norm(f"{first} {last}").lower()


def spectrum_people(values: List[List[str]]) -> List[Person]:
    """Everyone on the Spectrum campaign on this tab, copies merged."""
    out: Dict[str, Person] = {}
    for chart in obcl_charts.find_charts(values, first_label=COL_FIRST,
                                         last_label=COL_LAST):
        end = chart.get("end_row") or chart["start_row"]
        for rownum in range(chart["start_row"], end + 1):
            row = values[rownum - 1] if rownum - 1 < len(values) else []
            first = _cell(row, chart, COL_FIRST)
            last = _cell(row, chart, COL_LAST)
            if not first or not last or first == COL_FIRST:
                continue
            if "spectrum" not in _cell(row, chart, COL_CAMPAIGN).lower():
                continue
            p = out.setdefault(_key(first, last), Person(first, last))
            p.email = p.email or _cell(row, chart, COL_EMAIL)
            p.showed |= "showed" in _cell(row, chart, COL_STATUS).lower()
            p.bg_status = p.bg_status or _cell(row, chart, COL_BG)
            p.id_done |= _cell(row, chart, COL_ID_DONE).upper() == "TRUE"
            p.bg_done |= _cell(row, chart, COL_BG_DONE).upper() == "TRUE"
    return list(out.values())


def showed(values: List[List[str]]) -> List[Person]:
    return [p for p in spectrum_people(values) if p.showed]


def open_week(tab_name: str = ""):
    """(worksheet, values) for this week's D2D OBCL tab."""
    from automations.digi_docs import run as dd_run
    return dd_run._open_tab(tab_name)
