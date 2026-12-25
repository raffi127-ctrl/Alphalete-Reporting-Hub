"""Credico overrides, week by week (Eve 2026-12-25).

Source path:
    Tableau -> Overrides ICD View -> ORG OVERRIDE SUMMARY
    -> 'Select Overrides' = Credico -> 'Period' = (All)
    -> one column per cl.Processed Week, one row per ICD owner + campaign.

Each amount goes in the sheet week whose DATE it carries. The 'Period' month is
only a way to navigate: "Nov" runs 11/22 to 12/13, so it never decides a week.

FROM 11.22.26 ON. Up to P10-2026 (October) Credico was one monthly lump from the
NetSuite ledger, added to one week. October's five weeks (10/18-11/15) add up
exactly to the lump already on 11.15.26, so filling those weeks one by one would
count that money twice. Weeks before the cut keep the lump.

ON THE TAB it has its own table, CREDICO OVERRIDES ONLY, under the captain/special
one: a cell per owner and week (campaigns shown as a sum), and the owner's amount
is also part of their ALL ORG cell, like captain/special.

A week's Credico is published about a week after its regular overrides, so it
normally lands through the backtrack (5 weeks), not on the week's first fill.
"""
from __future__ import annotations

import re
from pathlib import Path

from automations.override_bulletin import fill as F
from automations.override_bulletin import markers as M
from automations.override_bulletin import pulls as P
from automations.override_bulletin.sums import Sum, cell, is_bot_sum

OUT_DIR = Path("output/override_bulletin/credico")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
          "nov", "dec")
_TOTALS = ("total general", "grand total", "total", "override grand total to icd")
_REGULAR_PERIOD = re.compile(r"^period \d{4}-\d+$", re.I)
F_WEEK = re.compile(r"^\d{1,2}\.\d{1,2}\.\d{2,4}$")
_ITEMS = (".tabMenuItemName", "[role='option']", "[role='menuitem']",
          ".tabComboBoxMenuItem", ".tabMenuItem")


def parse(rows):
    """{'12.6.26': {'owner name': Sum([110.5, 31.5])}} — every week in the
    crosstab, one amount per campaign. Raises when the download is not Credico or
    the owners do not add up to the view's own total."""
    if any(_REGULAR_PERIOD.match(str(c).strip()) for r in rows[:6] for c in r):
        raise ValueError("the download carries the regular overrides, not Credico")
    hdr_i, cols = None, {}
    for i, r in enumerate(rows[:8]):
        found = {}
        for c, v in enumerate(r):
            m = P._WK_HDR.match(str(v).strip())
            if m:
                found[c] = f"{int(m[1])}.{int(m[2])}.{m[3][-2:]}"
        if found:
            hdr_i, cols = i, found
            break
    if hdr_i is None:
        raise ValueError("no week dates in the Credico download")
    parts, totals, cur = {}, {}, None
    for r in rows[hdr_i + 1:]:
        name = str(r[0]).strip() if r else ""
        is_total = name.lower() in _TOTALS
        if is_total:
            cur = None
        elif name:
            cur = P._norm_name(name)
        for c, wk in cols.items():
            v = P._num_locale(r[c]) if c < len(r) else None
            if not v:
                continue
            if is_total:
                totals[wk] = round(totals.get(wk, 0) + v, 2)
            elif cur:
                parts.setdefault(wk, {}).setdefault(cur, []).append(v)
    out = {wk: {o: Sum(a) for o, a in who.items()} for wk, who in parts.items()}
    for wk, tot in totals.items():
        got = round(sum(out.get(wk, {}).values()), 2)
        if abs(got - tot) > 0.05:
            raise ValueError(f"Credico {wk}: owners add up to {got:,.2f}, the "
                             f"view says {tot:,.2f}")
    return out


def _pick_all_periods(page):
    """Open the dropdown that lists months and pick its '(All)' entry — '(Todo)'
    on a Spanish login, so it is found by its parenthesis, not its text."""
    fr = page.frame_locator('iframe[title="Data Visualization"]')
    boxes = fr.locator(".tabComboBox")
    for i in range(min(boxes.count(), 12)):
        try:
            boxes.nth(i).click(timeout=15_000)
        except Exception:  # noqa: BLE001
            continue
        page.wait_for_timeout(2_500)
        for sel in _ITEMS:
            loc = fr.locator(sel)
            n = min(loc.count(), 60)
            if not n:
                continue
            texts = [" ".join((loc.nth(j).inner_text(timeout=3_000) or "").split())
                     for j in range(n)]
            if any(t.lower() in MONTHS for t in texts):
                every = [j for j, t in enumerate(texts) if t.startswith("(")]
                if not every:
                    raise RuntimeError(f"Period offers no '(All)': {texts}")
                loc.nth(every[0]).click(timeout=15_000)
                page.wait_for_timeout(12_000)
                return
            break
        page.keyboard.press("Escape")
        page.wait_for_timeout(800)
    raise RuntimeError("no dropdown lists the Credico months")


def _hook(page, _viz=None):
    # Clicked like a person would: URL parameters do not reach these filters
    # (carlos_security_ledger, 2026-11-29).
    from automations.carlos_security_ledger.run import _pick_combo
    if not _pick_combo(page, "Credico", "org"):
        raise RuntimeError("'Select Overrides' offers no Credico")
    _pick_all_periods(page)


_CACHE = {}


def by_week(*, page=None, verbose=True):
    """parse() of the live view, downloaded once per process (the fill and its
    backtrack share it). Raises when it cannot be read: the caller decides."""
    if "all" not in _CACHE:
        from automations.shared.tableau_patchright import download_crosstab_patchright
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        path = OUT_DIR / "credico_org.csv"
        download_crosstab_patchright(P.ORG_SUMMARY_VIEW, P.ORG_SUMMARY_SHEET, path,
                                     page=page, verbose=verbose, pre_export=_hook)
        _CACHE["all"] = parse(P.read_crosstab(path))
        if verbose:
            for wk, who in _CACHE["all"].items():
                if M.credico_is_weekly(wk):
                    print(f"  credico {wk}: ${sum(who.values()):,.2f} — " + ", ".join(
                        f"{o} {float(v):,.2f}" for o, v in who.items()))
    return _CACHE["all"]


def for_week(week, *, page=None, verbose=True):
    """{owner_norm: Sum} for one sheet week; {} before the cut or not published."""
    if not M.credico_is_weekly(week):
        return {}
    return by_week(page=page, verbose=verbose).get(week, {})


# --------------------------------------------------------------------------
# The CREDICO OVERRIDES ONLY table on the tab
# --------------------------------------------------------------------------
# It sits BELOW the captain/special block on purpose: every reader of the tab
# takes the names above that block as the org roster.
TABLE_TITLE = "CREDICO OVERRIDES ONLY"


def find_table(vals, aliases=None):
    """{'header': row, 'total': row, 'owners': {key: row}, 'weeks': {label: col0}}
    with 1-based rows, or None when the tab has no such table."""
    start = next((i for i, r in enumerate(vals) if r and
                  " ".join(str(r[0]).split()).upper() == TABLE_TITLE), None)
    if start is None:
        return None
    t = {"header": start + 1, "total": None, "owners": {},
         "weeks": {str(h).strip(): c for c, h in enumerate(vals[start])
                   if F_WEEK.match(str(h).strip())}}
    for i in range(start + 1, len(vals)):
        name = str(vals[i][0]).strip() if vals[i] else ""
        if not name:
            break
        if name.lower() == "total":
            t["total"] = i + 1
            break
        t["owners"][F.canon(name, aliases)] = i + 1
    return t


def table_week(vals, table, week):
    """{key: amount} the table holds for a week, or None when it has no such week."""
    c = table["weeks"].get(week) if table else None
    if c is None:
        return None
    out = {}
    for k, r in table["owners"].items():
        v = P._num_locale(vals[r - 1][c]) if c < len(vals[r - 1]) else None
        if v is not None:
            out[k] = v
    return out


def resolve(vals, weeks, *, aliases=None, page=None, verbose=True):
    """{week: {key: amount} or None}. Fresh from Tableau when published there,
    else the table's own amounts, else None (= do not touch that week)."""
    live = {}
    if any(M.credico_is_weekly(w) for w in weeks):
        try:
            live = by_week(page=page, verbose=verbose)
        except Exception as e:  # noqa: BLE001
            print("  ⚠ Credico view unavailable ({}: {}) — using the table".format(
                type(e).__name__, str(e).splitlines()[0][:140]))
    table = find_table(vals, aliases)
    out = {}
    for w in weeks:
        if M.credico_is_weekly(w) and w in live:
            out[w] = F.rekey(live[w], aliases)
        else:
            out[w] = table_week(vals, table, w)
    return out


def write_table(ws, by_wk, *, aliases=None, write=False):
    """Bring the table's cells up to `by_wk`. An owner with no row gets one. A
    formula somebody typed is left alone. Returns the cells written."""
    if write and ws.title == F.OLD_HAND_TAB:
        raise RuntimeError(f"refusing to write the live tab {F.OLD_HAND_TAB!r}")
    vals = ws.get_all_values()
    table = find_table(vals, aliases)
    if table is None:
        print(f"⚠ no {TABLE_TITLE!r} table on {ws.title!r} — credico not listed")
        return []
    roster = F.read_roster(ws, aliases)
    new = sorted({k for who in by_wk.values() for k, v in (who or {}).items() if v}
                 - set(table["owners"]))
    for k in [k for k in new if k not in roster]:
        print(f"  ⚠ Credico for {k!r}, who is not on the tab — not counted")
    new = [k for k in new if k in roster]
    if new and write:
        for k in new:
            _add_owner(ws, table, roster[k][2])
            print(f"  added a Credico row for {roster[k][2]}")
            vals = ws.get_all_values()
            table = find_table(vals, aliases)
    elif new:
        print(f"[dry-run] would add Credico rows for {', '.join(new)}")
    forms = ws.get_values(value_render_option="FORMULA")
    ups = []
    for wk, who in by_wk.items():
        c = table["weeks"].get(wk)
        if c is None or not who:
            continue                       # not published yet: the week stays blank
        for k, r in table["owners"].items():
            val = who.get(k, 0)
            old = P._num_locale(vals[r - 1][c]) if c < len(vals[r - 1]) else None
            raw = forms[r - 1][c] if (r - 1 < len(forms)
                                      and c < len(forms[r - 1])) else ""
            if old is not None and abs(old - val) <= 0.01:
                continue
            if str(raw).startswith("=") and not is_bot_sum(raw):
                print(f"  ⚠ {F._col_letter(c)}{r} holds a typed formula — left alone")
                continue
            ups.append({"range": f"{F._col_letter(c)}{r}", "values": [[cell(val)]]})
    print("{} {} cell(s) of the Credico table".format(
        "wrote" if write else "[dry-run] would write", len(ups)))
    if ups and write:
        ws.batch_update(ups, value_input_option="USER_ENTERED")
    return ups


def _add_owner(ws, table, display):
    """New row just above the LAST owner: inside the Total's =SUM range, so the
    sheet widens it by itself."""
    at = max(table["owners"].values())               # 1-based row of the last owner
    first = min(table["weeks"].values())
    ws.spreadsheet.batch_update({"requests": [
        {"insertDimension": {"range": {"sheetId": ws.id, "dimension": "ROWS",
                                       "startIndex": at - 1, "endIndex": at},
                             "inheritFromBefore": True}}]})
    last = F._col_letter(max(table["weeks"].values()))
    a = F._col_letter(first)
    ws.batch_update([
        {"range": f"A{at}", "values": [[display]]},
        {"range": f"{F._col_letter(first - 1)}{at}",
         "values": [[f"=SUM({a}{at}:{last}{at})"]]}],
        value_input_option="USER_ENTERED")


if __name__ == "__main__":
    by_week()
