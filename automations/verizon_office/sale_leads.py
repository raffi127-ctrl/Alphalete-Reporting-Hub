"""The sold houses off Nico's Optix, for the Verizon Order Log.

WHERE THEY COME FROM: the Lucy Optix Chrome extension in the office's own
Chrome (automations/icd_alerts/optix_extension, 1.0.3) sends every house
marked "Sale Made" today -- its address / city / state / zip / phone /
customer-name fields and the Verizon order number Optix writes into the
disposition ("Sale Made - Wireless - 281630024") -- to the relay, which keeps
one row per office + order on the 'VZ Sale Leads' tab of the Lucy Access App
workbook (resources/icd-alerts-relay.gs, _upsertSaleLeads).

WHY: Credico's daily Sales Verification names the customer and nothing else
to find them by (order_log_tab's docstring: no phone, zip, e-mail or account
number). Carlos 2026-11-30: "more info on there versus waiting until the
direct deposit comes in". Megan's yes to sending the sold houses: 2026-12-02.

WHAT THIS DOES: reads that tab and turns each row's Fields JSON into Order Log
columns -- Address (street, city ST), Zip, Phone # -- keyed by Order #. The
Optix field NAMES are not known until the first real send (the extension
picks fields by name pattern and ships the row's column names alongside), so
pick() works by pattern too, and `--probe` prints the names it saw, no values.

    python -m automations.verizon_office.sale_leads --office nicolas           # what the tab holds, per order
    python -m automations.verizon_office.sale_leads --office nicolas --probe   # Optix field names only

Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Dict, Iterable, List, Optional, Sequence

TAB = "VZ Sale Leads"

# Order Log column <- Optix field-name patterns, first match wins per column.
# Street first, so "Address1" lands in the street and "Address2" (apt/unit)
# is appended after it. State before city: "stateCode" must not be read as
# a city because it contains neither word.
_PICK = (
    ("street", re.compile(r"street|addr(ess)?(line)?_?1?$|^address$|addr1|address1", re.I)),
    ("unit",   re.compile(r"addr(ess)?(line)?_?2|address2|apt|unit|suite", re.I)),
    ("zip",    re.compile(r"zip|postal", re.I)),
    ("state",  re.compile(r"state", re.I)),
    ("city",   re.compile(r"city|town", re.I)),
    ("phone",  re.compile(r"phone|mobile|mtn|^tn$|telephone|contact_?no|contactnumber", re.I)),
)
_NOISE = re.compile(r"^(n/?a|null|none|undefined|-+)$", re.I)


def _clean(v) -> str:
    s = " ".join(str(v if v is not None else "").split())
    return "" if _NOISE.match(s) else s


def _phone(s: str) -> str:
    digits = re.sub(r"\D", "", s)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) == 10 else ""


def pick(fields: Dict[str, object]) -> Dict[str, str]:
    """Order Log columns off one Optix row's fields: {'Address', 'Zip', 'Phone #'},
    blanks dropped. Address = 'street[, unit], City ST'."""
    got: Dict[str, str] = {}
    for key, rx in _PICK:
        for name, val in fields.items():
            if key in got or not rx.search(str(name)):
                continue
            # a street pattern must not swallow the unit / zip / city fields
            if key == "street" and any(r.search(str(name)) for k, r in _PICK if k in ("unit", "zip", "state", "city", "phone")):
                continue
            v = _clean(val)
            if v:
                got[key] = v
    out: Dict[str, str] = {}
    street = got.get("street", "")
    if got.get("unit") and street:
        street = "%s, %s" % (street, got["unit"])
    city = got.get("city", "")
    if city.isupper():
        city = city.title()
    state = got.get("state", "")
    if len(state) <= 2:
        state = state.upper()
    tail = " ".join(x for x in (city, state) if x)
    if street and tail:
        out["Address"] = "%s, %s" % (street, tail)
    elif street or tail:
        out["Address"] = street or tail
    z = re.sub(r"[^\d-]", "", got.get("zip", ""))[:10]
    if len(z) >= 5:
        out["Zip"] = z[:5]
    p = _phone(got.get("phone", ""))
    if p:
        out["Phone #"] = p
    return out


def parse(values: Sequence[Sequence[str]], office_key: str = "nicolas") -> Dict[str, Dict[str, str]]:
    """{Order #: {'Address', 'Zip', 'Phone #', 'Rep'}} off the tab as read
    (header row first). Header-resolved, never fixed letters. Rows of other
    offices are skipped; a bad Fields JSON cell is skipped, not fatal."""
    if not values:
        return {}
    head = {" ".join(str(h).split()).lower(): i for i, h in enumerate(values[0])}
    need = ("office", "order #", "fields json")
    if any(n not in head for n in need):
        return {}
    i_off, i_ord, i_fld = (head[n] for n in need)
    i_rep = head.get("rep")
    out: Dict[str, Dict[str, str]] = {}
    for row in values[1:]:
        if len(row) <= max(i_off, i_ord, i_fld):
            continue
        if str(row[i_off]).strip().lower() != office_key:
            continue
        order = re.sub(r"\D", "", str(row[i_ord]))
        if not order:
            continue
        try:
            fields = json.loads(str(row[i_fld]) or "{}")
        except ValueError:
            continue
        if not isinstance(fields, dict):
            continue
        got = pick(fields)
        if i_rep is not None and i_rep < len(row) and _clean(row[i_rep]):
            got["Rep"] = _clean(row[i_rep])
        if got:
            out[order] = got
    return out


def field_names(values: Sequence[Sequence[str]], office_key: str = "nicolas") -> List[str]:
    """Every Optix column name the extension has reported for this office
    (names only, never values) -- the answer to 'does Optix have a phone?'."""
    if not values:
        return []
    head = {" ".join(str(h).split()).lower(): i for i, h in enumerate(values[0])}
    if "field names" not in head or "office" not in head:
        return []
    seen: List[str] = []
    for row in values[1:]:
        if len(row) <= head["field names"] or str(row[head["office"]]).strip().lower() != office_key:
            continue
        try:
            for n in json.loads(str(row[head["field names"]]) or "[]"):
                if n not in seen:
                    seen.append(str(n))
        except ValueError:
            pass
    return seen


def _values() -> List[List[str]]:
    import gspread
    from automations.icd_alerts import post as P
    from automations.recruiting_report.fill import _retry, open_by_key
    book = open_by_key(P.RELAY_SPREADSHEET_ID)
    try:
        ws = book.worksheet(TAB)
    except gspread.WorksheetNotFound:
        return []        # nothing sent yet (or the relay script predates it)
    return _retry(lambda: ws.get_all_values())


def read(office_key: str = "nicolas") -> Dict[str, Dict[str, str]]:
    """Live: {Order #: columns} for the office. Empty when the tab is absent."""
    return parse(_values(), office_key)


def main(argv: Optional[Iterable[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--office", default="nicolas")
    ap.add_argument("--probe", action="store_true", help="Optix field names only, no values")
    a = ap.parse_args(argv)
    vals = _values()
    if not vals:
        print("'%s' tab is empty or absent -- the extension has not sent a sold house yet "
              "(or the relay still runs the pre-2026-12 script)" % TAB)
        return 1
    if a.probe:
        names = field_names(vals, a.office)
        print("%d Optix field name(s) reported for %s:" % (len(names), a.office))
        for n in names:
            print("  " + n)
        has_phone = [n for n in names if _PICK[5][1].search(n)]
        print("phone-like field: %s" % (", ".join(has_phone) or "NONE -- Optix has no phone on Lead Details"))
        return 0
    got = parse(vals, a.office)
    print("%d sold house(s) for %s" % (len(got), a.office))
    for order, cols in sorted(got.items()):
        print("  %s  %s" % (order, "  ".join("%s=%s" % (k, v) for k, v in cols.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
