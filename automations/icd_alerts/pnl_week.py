"""One week of the owner's PNL: the arithmetic, no browser, no Google.

    Brought In  -- what the rep brought in (DD, Tableau, "Total $ to ICD")
    Got Paid    -- what Apex paid them (Gross Pay)
    Profit/Loss -- Brought In - Got Paid x 1.12   (12% payroll tax)

Carlos's Loom (2026-10-26), checked against four weeks Jairo's office did by
hand (WE 5/25-6/15/2025, 2026-12-04): same pay, same totals.

WHO IS ON IT
  * every rep in the owner's DD that week, paid or not;
  * THE OWNER, with what Apex paid him (Raf via Maud, 2026-12-07: "for your
    project it can include the owner's pay"). The hand-made sheet left Jairo
    out ($1,000 in Apex, $0 on the sheet, WE 6/8/2025); this one does not;
  * not the people Apex paid for OTHER offices: Jairo's Apex pays ~390 people,
    his DD has ~40. Only DD reps and the owner come off the export.
A rep with $0 in and $0 paid is left off (noise, 2026-12-04).
Office admins are not on it: nobody has said they belong, and Apex's admin
list is the whole company's, not this office's.

Nothing here leaves the owner's computer; pnl_sheet writes it to HIS Google.
"""
from __future__ import annotations

import csv
import datetime as dt
from typing import Dict, List, Optional, Tuple

TAX = 1.12
SECTIONS = ("Owner", "Office Admins", "Sales Reps", "Contractors")
REP_SECTIONS = ("Sales Reps", "Contractors")
NO_REP = "(no rep)"
NO_REP_LABEL = "Office (DD with no rep)"


def _num(s) -> float:
    t = str(s or "").strip().replace("$", "").replace(",", "")
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    try:
        v = float(t)
    except ValueError:
        return 0.0
    return -v if neg else v


def _norm(s) -> str:
    return " ".join(str(s or "").lower().replace(".", " ").split())


def _first_last(name: str) -> str:
    w = _norm(name).split()
    return "%s %s" % (w[0], w[-1]) if len(w) > 1 else " ".join(w)


def apex_sections(text: str):
    """((start, end), {section: {name: gross pay}}) for an Apex export."""
    per, sec, hdr = None, None, None
    out: Dict[str, Dict[str, float]] = {s: {} for s in SECTIONS}
    for line in text.lstrip("﻿").splitlines():
        t = line.strip()
        if t.startswith("Pay Period,"):
            try:
                a, b = t.split(",", 1)[1].split(" - ")
                per = tuple(dt.datetime.strptime(x.strip().strip('"'),
                                                 "%m/%d/%Y").date()
                            for x in (a, b))
            except ValueError:
                pass
        elif t in SECTIONS:
            sec, hdr = t, None
        elif t.startswith("Total,") or t.startswith("Company Total"):
            sec, hdr = None, None
        elif sec and hdr is None and t.startswith("First Name"):
            hdr = next(csv.reader([t]))
        elif sec and hdr and t:
            d = dict(zip(hdr, next(csv.reader([t]))))
            name = ("%s %s" % ((d.get("First Name") or "").strip(),
                               (d.get("Last Name") or "").strip())).strip().title()
            if name:
                out[sec][name] = out[sec].get(name, 0.0) + _num(d.get("Gross Pay"))
    return per, out


def _find(name: str, pay: Dict[str, float]) -> Optional[str]:
    """The Apex name for a DD / owner name: full name, then first + last
    (Tableau keeps middle names). None when not there -- never a guess."""
    full = {_norm(n): n for n in pay}
    fl = {_first_last(n): n for n in pay}
    return full.get(_norm(name)) or fl.get(_first_last(name))


class Week:
    """The rows, the totals, and who could not be found."""

    def __init__(self, we: dt.date, period, rows, no_rep: float,
                 not_in_apex: List[str], owner_found: bool):
        self.we, self.period = we, period
        self.rows = rows                  # [(name, brought in, paid, p/l, note)]
        self.no_rep = no_rep              # DD with no rep on it
        self.not_in_apex = not_in_apex    # DD reps Apex has no pay line for
        self.owner_found = owner_found

    @property
    def brought_in(self) -> float:
        return round(sum(r[1] for r in self.rows) + self.no_rep, 2)

    @property
    def paid(self) -> float:
        return round(sum(r[2] for r in self.rows), 2)

    @property
    def tax(self) -> float:
        return round(self.paid * (TAX - 1), 2)

    @property
    def office_pnl(self) -> float:
        return round(self.brought_in - self.paid * TAX, 2)


def build(we: dt.date, period, dd: Dict[str, float],
          apex: Dict[str, Dict[str, float]], owner: str) -> Week:
    """One week. `dd` = {rep: DD $} for week `we`; `apex` = apex_sections()."""
    reps_pay: Dict[str, float] = {}
    for s in REP_SECTIONS:
        for n, v in apex.get(s, {}).items():
            reps_pay[n] = reps_pay.get(n, 0.0) + v
    everyone: Dict[str, float] = {}
    for s in SECTIONS:
        for n, v in apex.get(s, {}).items():
            everyone[n] = everyone.get(n, 0.0) + v

    rows, missing, used = [], [], set()
    owner_key = _norm(owner)
    for rep in sorted(dd):
        if rep == NO_REP:
            continue
        if owner_key and (_norm(rep) == owner_key
                          or _first_last(rep) == _first_last(owner)):
            continue                          # the owner gets his own row below
        a = _find(rep, reps_pay)
        paid = reps_pay.get(a, 0.0) if a else 0.0
        if a:
            used.add(a)
        else:
            missing.append(rep)
        brought = dd.get(rep, 0.0)
        if not brought and not paid:
            continue
        rows.append((rep, round(brought, 2), round(paid, 2),
                     round(brought - paid * TAX, 2),
                     "" if a else "not in Apex this week"))
    owner_found = False
    if owner:
        a = _find(owner, everyone)
        o_dd = next((v for r, v in dd.items() if r != NO_REP and (
            _norm(r) == owner_key or _first_last(r) == _first_last(owner))), 0.0)
        o_paid = everyone.get(a, 0.0) if a else 0.0
        owner_found = bool(a)
        if o_dd or o_paid:
            rows.append(("%s (owner)" % owner, round(o_dd, 2), round(o_paid, 2),
                         round(o_dd - o_paid * TAX, 2), ""))
    return Week(we, period, rows, round(dd.get(NO_REP, 0.0), 2), missing,
                owner_found)


def grid(w: Week) -> List[List]:
    """What goes on the week's tab, top to bottom."""
    span = ("%s - %s" % (w.period[0].strftime("%m/%d/%Y"),
                         w.period[1].strftime("%m/%d/%Y")) if w.period else "?")
    out: List[List] = [
        ["PNL -- week ending %s" % w.we.strftime("%m/%d/%Y"), "", "", "", ""],
        ["Apex pay period %s. Profit/Loss = Brought In - Got Paid x %.2f"
         % (span, TAX), "", "", "", ""],
        ["", "", "", "", ""],
        ["Name", "Brought In", "Got Paid", "Profit/Loss", "Note"],
    ]
    for r in sorted(w.rows, key=lambda r: r[3], reverse=True):
        out.append(list(r))
    if w.no_rep:
        out.append([NO_REP_LABEL, w.no_rep, 0.0, w.no_rep, ""])
    out += [
        ["", "", "", "", ""],
        ["Total Brought In", w.brought_in, "", "", ""],
        ["Total Payroll", w.paid, "", "", ""],
        ["Payroll Tax (12%)", w.tax, "", "", ""],
        ["PNL Office", w.office_pnl, "", "", ""],
    ]
    return out


def summary_line(w: Week) -> str:
    """For the relay: counts only, never money."""
    line = "PNL WE %s: %d rows" % (w.we.isoformat(), len(w.rows))
    line += "; owner %s" % ("in" if w.owner_found else "NOT found in Apex")
    if w.not_in_apex:
        line += "; %d DD reps not in Apex" % len(w.not_in_apex)
    return line
