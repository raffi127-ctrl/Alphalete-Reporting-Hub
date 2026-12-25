"""Org Revenue tab on Carlos's Business & Personal P&L (Carlos 2026-12-25).

    "make a table that shows how much everyone that I get an override off of is bringing in
     in revenue, by week ending ... resort it so that the person who's got the highest DD is
     at the top. Then a table of how much in overrides I'm making off of my first-generation
     people every week ending. And a table on how much I'm making off of the people in depth,
     so second and third gens, etc."

Sources (all read-only):
  * DD per ICD per week  - org bulletin workbook, tab 'Org DDs Ongoing Report' (weeks labeled by
    their Sunday, e.g. ' 12.20.26 ').
  * Override per ICD per week - this P&L, tab 'Override by ICD (Tableau)' (Lucy 2 pulls Tableau
    Overrides ICD View -> MY OVERRIDE SUMMARY), plus 'Credico Overrides (Tableau)' for the
    Credico program (posts about a month late).
  * Override rate per ICD - tab 'Override Detail (probe)', the MY OVERRIDE DETAILED SUMMARY
    view's 'Override Variable' column (refresh: carlos_security_ledger --detail-probe <period>).

First gens = Carlos's pick 12/25: the 7% ICDs on Tableau (Khalil, MJ, Akib, Aiysha, David
Martinez) + Cody Cannon (4%, his half). Nico is his first gen on the Org Tree (Credico, so no
Tableau rate). Everyone else he gets an override off of is "depth".
The tab is rebuilt from scratch every run (it is only this job's output), so the sort is always
by the newest week. Python 3.9-safe.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import re

from automations.carlos_finance.tiller_sync import PNL, _svc, log

TAB = "Org Revenue"
BULLETIN = "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E"
DD_TAB = "Org DDs Ongoing Report"
ICD_TAB = "Override by ICD (Tableau)"
CREDICO_TAB = "Credico Overrides (Tableau)"
PROBE_TAB = "Override Detail (probe)"
SELF = "carloshidalgo"
FIRST_GEN = {"khalilmansour", "amjadmalhas", "akibchowdhury", "aiyshamariano", "davidmartinez",
             "codycannon", "nicolasmurrugarra"}
CREDICO = set()        # filled by overrides(): ICDs with Credico override lines
ACTIVE_WEEKS = 13
GOAL = 15000.0         # Carlos 12/25: $15k a week in first-gen overrides
OFFICE_GOAL = 50000.0  # Carlos 12/25: $50k a week of his own office's DD
BOARD = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"   # Vantura Master Sales Board, hidden RAW tab = Tableau ICD dd Detail
OFFICE_WEEKS = 5      # an ICD is on the tab if he paid an override in the last 13 weeks
FIRST_WEEK = dt.date(2026, 1, 4)

INK, BAND, HEAD, TOTAL = (0.20, 0.18, 0.50), (0.33, 0.29, 0.71), (0.93, 0.92, 0.99), (0.95, 0.94, 0.91)


def key(name: str) -> str:
    """One spelling per person across Tableau and the bulletin ('Roshan Amin Ahmad' = 'Roshan Ahmad',
    'Carlos Hidalgo TX' = 'Carlos Hidalgo', 'Ryan McSpadden' = 'Ryan Mcspadden')."""
    n = re.sub(r"\s+tx\s*$", "", str(name).strip().lower())
    return re.sub(r"[^a-z]", "", n.replace(" amin ", " "))


def money(x) -> float:
    s = str(x).strip()
    try:
        return float(re.sub(r"[^\d.\-]", "", s) or 0)
    except ValueError:
        return 0.0


def bulletin_dd(rows: list) -> tuple:
    """({key: {week Sunday: DD}}, {key: display name}) from the 'Org DDs Ongoing Report' tab."""
    weeks = {}
    for c, h in enumerate(rows[0] if rows else []):
        m = re.match(r"^\s*(\d{1,2})\.(\d{1,2})\.(\d{2})\s*$", str(h))
        if m:
            weeks[c] = dt.date(2000 + int(m.group(3)), int(m.group(1)), int(m.group(2)))
    dd, names = collections.defaultdict(dict), {}
    for r in rows[1:]:
        name = str(r[0]).strip() if r else ""
        if name.lower().startswith("total"):              # ' Total - Raf' ends the ICD list
            break
        if not name:
            continue
        k = key(name)
        names.setdefault(k, re.sub(r"\s+TX$", "", name))
        for c, w in weeks.items():
            if c < len(r) and str(r[c]).strip():
                dd[k][w] = dd[k].get(w, 0.0) + money(r[c])
    return dd, names


def overrides(icd_rows: list, credico_rows: list) -> tuple:
    """({key: {week Sunday: override incl. Credico}}, {key: name})."""
    out, names = collections.defaultdict(lambda: collections.defaultdict(float)), {}
    for r in icd_rows:
        if len(r) < 6:
            continue
        try:
            w = dt.datetime.strptime(r[0].strip(), "%b %d, %Y").date()
        except ValueError:
            continue
        out[key(r[3])][w] += money(r[5])
        names.setdefault(key(r[3]), r[3].strip())
    for r in credico_rows:
        if len(r) < 5 or r[3] == "Period Total" or not r[1].strip() or r[1].startswith("Override Grand Total"):
            continue
        try:
            w = dt.datetime.strptime(r[3].strip(), "%m/%d/%Y").date()
        except ValueError:
            continue
        out[key(r[1])][w] += money(r[4])
        names.setdefault(key(r[1]), r[1].strip())
        CREDICO.add(key(r[1]))
    return out, names


def rates(probe_rows: list) -> dict:
    """{key: '7%'} from the MY OVERRIDE DETAILED SUMMARY dump (column G = Override Variable)."""
    seen, on = collections.defaultdict(set), False
    for r in probe_rows:
        if r and str(r[0]).startswith("## "):
            on = str(r[0]).startswith("## MY OVERRIDE DETAILED")
            continue
        if on and len(r) > 6 and r[1] != "ICD Subtotal" and re.match(r"^\d+(\.\d+)?%$", str(r[6]).strip()):
            seen[key(r[0])].add(str(r[6]).strip().replace(".00%", "%"))
    return {k: " / ".join(sorted(v, key=lambda x: -float(x[:-1]))) for k, v in seen.items()}


def office_reps(raw_rows: list, weeks: int = OFFICE_WEEKS) -> dict:
    """Carlos's own office: DD and reps who made money, per week, from the board's RAW tab (one row per paid line:
    Week Ending | Rep Name | ... | Total $ to ICD in col H). Week labels are typed numbers ('12.2' = 12.20), so weeks
    are kept in the order they appear. Weekly totals match the bulletin's 'Carlos Hidalgo TX' DD to the dollar."""
    order, by = [], collections.defaultdict(lambda: collections.defaultdict(float))
    for r in raw_rows:
        r = list(r) + [""] * 8
        if not str(r[0]).strip():
            continue
        if r[0] not in by:
            order.append(r[0])
        s = str(r[7])
        by[r[0]][str(r[1]).strip()] += money(s) * (-1 if "(" in s and money(s) > 0 else 1)
    recent = order[-weeks:]
    if not recent:
        return {}
    tot = sum(sum(by[w].values()) for w in recent)
    reps = sum(sum(1 for k, x in by[w].items() if k and x > 0) for w in recent)
    if not reps:
        return {}
    avg = tot / reps
    return {"weekly_dd": tot / len(recent), "reps": reps / len(recent), "avg": avg,
            "need": OFFICE_GOAL / avg, "weeks": len(recent)}


def build(dd: dict, dd_names: dict, ov: dict, ov_names: dict, rate: dict, today: dt.date) -> dict:
    """Pure: everything the tab shows. Weeks newest first; rows sorted by the newest week."""
    weeks = sorted({w for d in ov.values() for w, x in d.items() if x and FIRST_WEEK <= w <= today}, reverse=True)
    if not weeks:
        raise ValueError("no override weeks found on %s" % ICD_TAB)
    recent = {w for w in weeks if w > weeks[0] - dt.timedelta(weeks=ACTIVE_WEEKS)}   # calendar weeks
    people = [k for k in ov if any(ov[k].get(w) for w in recent)]
    name = lambda k: dd_names.get(k) or ov_names.get(k) or k
    dd_weeks = [w for w in weeks if any(dd.get(k, {}).get(w) for k in people)]
    newest_dd = dd_weeks[0] if dd_weeks else weeks[0]

    # No DD on the bulletin lately but a known Tableau rate (David Martinez, Carlos 12/25): show the commission
    # Tableau paid that office = override / (rate x 0.92). Real DD runs ~12-48% above it, so it is labeled.
    est = set()
    dd = {k: dict(x) for k, x in dd.items()}
    for k in people:
        r = re.match(r"^(\d+(?:\.\d+)?)%$", rate.get(k, ""))
        if r and not any(dd.get(k, {}).get(w) for w in weeks[:4]):
            est.add(k)
            for w in weeks:
                if ov[k].get(w) and not dd.get(k, {}).get(w):
                    dd.setdefault(k, {})[w] = round(ov[k][w] / (float(r.group(1)) / 100 * 0.92), 2)

    def table(keys: list, src: dict, sort_week: dt.date, with_rate: bool) -> dict:
        keys = sorted(keys, key=lambda k: (-src.get(k, {}).get(sort_week, 0.0), name(k)))
        rows = []
        for k in keys:
            vals = [src.get(k, {}).get(w) for w in weeks]
            label = name(k) + (" (you)" if k == SELF else "") + (" · Tableau commission*" if src is dd and k in est else "")
            rows.append({"key": k, "name": label, "rate": rate.get(k, "Credico" if k in CREDICO else ""),
                         "year": sum(x or 0 for x in vals), "weeks": vals, "has_dd": k in dd})
        tot = [sum((r["weeks"][i] or 0) for r in rows) for i in range(len(weeks))]
        return {"rows": rows, "total": tot, "year": sum(tot), "rate": with_rate}

    first = [k for k in people if k in FIRST_GEN or k == SELF]      # Carlos 12/25: his office counts as a first gen
    depth = [k for k in people if k not in FIRST_GEN and k != SELF]
    t_dd = table(people, dd, newest_dd, False)
    t_dd_first = table(first, dd, newest_dd, False)      # Carlos 12/25: revenue split by generation too
    t_dd_depth = table(depth, dd, newest_dd, False)
    t_first = table(first, ov, weeks[0], True)
    t_depth = table(depth, ov, weeks[0], True)
    # the summary counts EVERY ICD on file (also ones who stopped paying), so it ties to the override report
    col = lambda keys: [sum(ov[k].get(w, 0.0) for k in keys) for w in weeks]
    summary = [("First gens (incl. your office)", col([k for k in ov if k in FIRST_GEN or k == SELF])),
               ("Depth (2nd gen and below)", col([k for k in ov if k not in FIRST_GEN and k != SELF]))]
    summary.append(("All overrides", [sum(s[1][i] for s in summary) for i in range(len(weeks))]))
    # $15k/week goal: what share of their DD the first gens pay you, over the last 4 weeks Credico has posted for
    gw = weeks[1:5] or weeks[:1]
    fg_dd_keys = [k for k in first if k in dd and k not in est]
    fo = sum(ov[k].get(w, 0.0) for k in fg_dd_keys for w in gw) / len(gw)
    fd = sum(dd[k].get(w, 0.0) for k in fg_dd_keys for w in gw) / len(gw)
    other = sum(ov[k].get(w, 0.0) for k in first if k not in fg_dd_keys for w in gw) / len(gw)
    goal = None
    if fd and fo:
        eff = fo / fd
        goal = {"target": GOAL, "now_ov": fo + other, "now_dd": fd, "eff": eff, "need_dd": (GOAL - other) / eff}
    return {"weeks": weeks, "dd": t_dd, "dd_first": t_dd_first, "dd_depth": t_dd_depth, "first": t_first, "depth": t_depth, "summary": summary, "goal": goal,
            "newest_dd": newest_dd, "est": [name(k) for k in est],
            "no_dd": [r["name"] for r in t_dd["rows"] if r["key"] not in est and (not r["has_dd"] or not any(r["weeks"][:4]))]}


def _we(w: dt.date) -> str:
    e = w + dt.timedelta(days=6)
    return "WE %s %d" % (e.strftime("%b"), e.day)


def layout(b: dict, today: dt.date) -> tuple:
    """(values grid, list of (kind, row index)) - columns: A spacer, B name, C rate, D 2026, E.. weeks."""
    W = [_we(w) for w in b["weeks"]]
    since = "Since " + _we(b["weeks"][-1])[3:]
    g, kinds = [], []

    def put(row, kind=""):
        g.append(row)
        kinds.append((kind, len(g) - 1))

    def num(x):
        return "" if x is None else round(x, 2)

    put(["", "Org revenue & overrides"], "title")
    put(["", "Updated %s. DD from the org bulletin; overrides from Tableau (Credico included, it posts about a month late). "
              "Each table is sorted by the newest week, biggest on top." % today.strftime("%b %d").replace(" 0", " ")], "note")
    put([])
    put(["", "OVERRIDES AT A GLANCE"], "band")
    put(["", "", "", since] + W, "head")
    for lbl, vals in b["summary"]:
        put(["", lbl, "", round(sum(vals), 2)] + [num(x) for x in vals], "total" if lbl == "All overrides" else "row")
    gl = b.get("goal")
    if gl:
        put(["", "Goal $%s/wk from first gens: they pay you about %.1f%% of their DD, so it takes about $%s/wk of first-gen DD "
                  "(now $%s/wk, giving you $%s/wk). Last 4 weeks with Credico in." % (
                      format(int(gl["target"]), ","), 100 * gl["eff"], format(int(round(gl["need_dd"], -3)), ","),
                      format(int(round(gl["now_dd"], -3)), ","), format(int(round(gl["now_ov"], -1)), ","))], "goal")
    oc = b.get("office")
    if oc:
        put(["", "Goal $%s/wk for your office: at your average of $%s per selling rep, it takes about %d selling reps "
                  "(now about %d a week, so about %d more). Last %d weeks." % (
                      format(int(OFFICE_GOAL), ","), format(int(round(oc["avg"], -1)), ","), round(oc["need"]),
                      round(oc["reps"]), max(0, round(oc["need"]) - round(oc["reps"])), oc["weeks"])], "goal")
    put([])
    for title, t, sub in (("REVENUE (DD) BY ICD", b["dd"], "DD"),
                          ("REVENUE (DD) BY FIRST GEN  ·  incl. your office", b["dd_first"], "DDgen"),
                          ("REVENUE (DD) BY 2ND GEN AND BELOW", b["dd_depth"], "DDgen"),
                          ("OVERRIDES FROM YOUR FIRST GENS", b["first"], "Override"),
                          ("OVERRIDES FROM DEPTH  ·  2nd gen and below", b["depth"], "Override")):
        put(["", title], "band")
        put(["", "ICD", "Rate" if t["rate"] else "", since] + W, "head")
        put(["", "Total", "", round(t["year"], 2)] + [round(x, 2) for x in t["total"]], "total")
        for r in t["rows"]:
            put(["", r["name"], r["rate"] if t["rate"] else "", round(r["year"], 2)] + [num(x) for x in r["weeks"]], "row")
        if sub == "DD" and b["est"]:
            put(["", "* %s: not on the org bulletin lately. Shown is the commission Tableau paid the office "
                      "(override / rate / 0.92). Real DD usually runs 12-48%% higher." % ", ".join(b["est"])], "note")
        if sub == "DD" and b["no_dd"]:
            put(["", "No DD on the org bulletin in the last 4 weeks: %s." % ", ".join(b["no_dd"])], "note")
        put([])
    put(["", "Rates are the 'Override Variable' on Tableau's MY OVERRIDE DETAILED SUMMARY (a % of each sale's commission, "
              "less 8% M&C), so they are not a % of DD."], "note")
    return g, kinds


def write(svc, g: list, kinds: list, ncols: int) -> None:
    tabs = {s["properties"]["title"]: s["properties"] for s in svc.get(spreadsheetId=PNL, fields="sheets.properties").execute()["sheets"]}
    if TAB not in tabs:
        p = svc.batchUpdate(spreadsheetId=PNL, body={"requests": [{"addSheet": {"properties": {
            "title": TAB, "gridProperties": {"rowCount": len(g) + 20, "columnCount": ncols, "frozenColumnCount": 4,
                                             "hideGridlines": True}}}}]}).execute()["replies"][0]["addSheet"]["properties"]
    else:
        p = tabs[TAB]
    sid = p["sheetId"]
    reqs = [{"updateSheetProperties": {"properties": {"sheetId": sid, "gridProperties": {
                "rowCount": len(g) + 20, "columnCount": ncols, "frozenColumnCount": 4, "hideGridlines": True}},
             "fields": "gridProperties(rowCount,columnCount,frozenColumnCount,hideGridlines)"}},
            {"unmergeCells": {"range": {"sheetId": sid}}},
            {"repeatCell": {"range": {"sheetId": sid}, "cell": {"userEnteredFormat": {}}, "fields": "userEnteredFormat"}}]
    svc.batchUpdate(spreadsheetId=PNL, body={"requests": reqs}).execute()
    svc.values().clear(spreadsheetId=PNL, range="'%s'" % TAB).execute()
    svc.values().update(spreadsheetId=PNL, range="'%s'!A1" % TAB, valueInputOption="RAW", body={"values": g}).execute()

    def rng(r0, r1, c0=1, c1=None):
        return {"sheetId": sid, "startRowIndex": r0, "endRowIndex": r1, "startColumnIndex": c0, "endColumnIndex": c1 or ncols}

    def fmt(r, f, c0=1, c1=None):
        return {"repeatCell": {"range": rng(r, r + 1, c0, c1), "cell": {"userEnteredFormat": f},
                               "fields": "userEnteredFormat(" + ",".join(f) + ")"}}

    color = lambda t: {"red": t[0], "green": t[1], "blue": t[2]}
    white = {"red": 1, "green": 1, "blue": 1}
    reqs = [{"repeatCell": {"range": rng(0, len(g), 3), "cell": {"userEnteredFormat": {
                "numberFormat": {"type": "CURRENCY", "pattern": "$#,##0;-$#,##0;–"}, "horizontalAlignment": "RIGHT"}},
             "fields": "userEnteredFormat(numberFormat,horizontalAlignment)"}},
            {"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": 0, "endIndex": 1},
                                           "properties": {"pixelSize": 16}, "fields": "pixelSize"}},
            {"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": 1, "endIndex": 2},
                                           "properties": {"pixelSize": 230}, "fields": "pixelSize"}},
            {"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": 2, "endIndex": 3},
                                           "properties": {"pixelSize": 70}, "fields": "pixelSize"}},
            {"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": 3, "endIndex": ncols},
                                           "properties": {"pixelSize": 92}, "fields": "pixelSize"}}]
    band_on = False
    for kind, r in kinds:
        if kind == "title":
            reqs.append(fmt(r, {"textFormat": {"bold": True, "fontSize": 18, "foregroundColor": color(INK)}}))
        elif kind == "goal":
            reqs.append(fmt(r, {"textFormat": {"bold": True, "fontSize": 10, "foregroundColor": color((0.55, 0.35, 0.0))},
                                "horizontalAlignment": "LEFT", "numberFormat": {"type": "TEXT"}}))
        elif kind == "note":
            reqs.append(fmt(r, {"textFormat": {"italic": True, "fontSize": 9, "foregroundColor": color((0.4, 0.4, 0.4))},
                                "horizontalAlignment": "LEFT", "numberFormat": {"type": "TEXT"}}))
        elif kind == "band":
            reqs += [{"mergeCells": {"range": rng(r, r + 1, 1, 4), "mergeType": "MERGE_ALL"}},
                     fmt(r, {"backgroundColor": color(BAND), "textFormat": {"bold": True, "fontSize": 11, "foregroundColor": white}})]
            band_on = False
        elif kind == "head":
            reqs.append(fmt(r, {"backgroundColor": color(HEAD), "horizontalAlignment": "CENTER",
                                "textFormat": {"bold": True, "foregroundColor": color(INK)}}))
        elif kind == "total":
            reqs.append(fmt(r, {"backgroundColor": color(TOTAL), "textFormat": {"bold": True}}))
        elif kind == "row":
            band_on = not band_on
            if not band_on:
                reqs.append(fmt(r, {"backgroundColor": color((0.975, 0.97, 1.0))}))
            reqs.append(fmt(r, {"horizontalAlignment": "CENTER"}, 2, 3))
    svc.batchUpdate(spreadsheetId=PNL, body={"requests": reqs}).execute()


def run(*, dry: bool) -> int:
    svc, today = _svc(), dt.date.today()
    v = svc.values()
    dd, dd_names = bulletin_dd(v.get(spreadsheetId=BULLETIN, range="'%s'!A1:HZ160" % DD_TAB).execute().get("values", []))
    ov, ov_names = overrides(v.get(spreadsheetId=PNL, range="'%s'!A2:F5000" % ICD_TAB).execute().get("values", []),
                             v.get(spreadsheetId=PNL, range="'%s'!A2:G3000" % CREDICO_TAB).execute().get("values", []))
    try:
        probe = v.get(spreadsheetId=PNL, range="'%s'!A1:K2000" % PROBE_TAB).execute().get("values", [])
    except Exception:  # noqa: BLE001  (rates are a nice-to-have)
        probe = []
    b = build(dd, dd_names, ov, ov_names, rates(probe), today)
    try:
        b["office"] = office_reps(v.get(spreadsheetId=BOARD, range="RAW!A2:H20000").execute().get("values", []))
    except Exception as e:  # noqa: BLE001  (the rest of the tab is still right)
        log("WARNING org revenue: office reps line skipped (%s: %s)" % (type(e).__name__, str(e)[:100]))
    g, kinds = layout(b, today)
    ncols = 4 + len(b["weeks"])
    log("org revenue: %d weeks, %d ICDs (%d first gens, %d depth), newest DD week %s, no DD: %s" % (
        len(b["weeks"]), len(b["dd"]["rows"]), len(b["first"]["rows"]), len(b["depth"]["rows"]), b["newest_dd"], b["no_dd"]))
    if dry:
        for row in g[:40]:
            print(row[:7])
        return 0
    write(svc, g, kinds, ncols)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    return run(dry=ap.parse_args(argv).dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
