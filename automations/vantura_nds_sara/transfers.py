"""Payroll Transfers -> the NDS Sales Board's day cells.

Carlos 2026-11-28, after Yahir's two sales under Stefany's login and
Eduardo's under Esmeralda's had to be moved on this board by hand: "yes" to
"do you want me to make the NDS Sales Board follow the list too? Then next
time, one row fixes that board as well, and no numbers have to be moved by
hand."

The board's day cells are SaraPlus's count per LOGIN (run.py). The board
workbook's 'Payroll Transfers' tab already says who really sold a sale --
payroll, the 9am rep pictures and the revenue board all read it -- and now
this board follows the same rows:

  * every tab row that names a Customer and / or a Sale Date (a row with
    neither is payroll's spelling fix, not a move -- skipped, as
    nds_metrics.rep_order_log does);
  * its lines on the 'NDS Order Log' tab, matched by payroll's own test
    (vantura_payroll.run._transfer_matches on Rep / Order Date / Customer);
    a line belongs to the FIRST row that matches, as in payroll;
  * units = the lines that count (nds_churn.compute.counts_as_order: no
    upgrades, tablets, watches or hotspots);
  * taken off the row the login's units landed on (run.board_key: the
    login's own row, or the real seller's on a whole-login day such as
    Esmeralda = Jacob) and added to the To Rep's row, in that day's column.

TWO PATHS, ONE RECORD.
  sweep()      a CLOSED day -- before run.target_day(), which the fill no
               longer rewrites: the two cells are moved once (never more
               than the login's cell holds).
  fill_moves() the day the fill is writing (today, or a re-fill with
               --date): the move is made inside the fill's own numbers, so
               SaraPlus's count, set every pass, already carries it.
Both write the tab's 'Sales Board' column BEFORE the board ("Fri 11/27:
moved 4 Stefany Zaldivar -> Yahir Uriel Lopez"), and the sweep never moves a
day that column already names -- so a failure can only miss a move
(visible on the tab), never make it twice. Hand moves are recorded the same
way (put the day in the column) and are left alone.

A line on another week than the board shows gets "not on this week's board
-- not changed" (the board holds one week; last week's totals are not
reopened). A row with no lines on the order log yet stays blank and is
looked at again on the next pass -- the order log fills at 6:30 with the
day before, so a sale reported the next morning moves on the 4pm pass.

    python -m automations.vantura_nds_sara.run --transfers                 # plan, no writes
    python -m automations.vantura_nds_sara.run --transfers --fill --yes    # move
    lucy rerun vantura_nds_sara --transfers --dry     (base_args are --fill --yes)
    lucy rerun vantura_nds_sara --transfers
"""
from __future__ import annotations

import datetime as dt
import re
from types import SimpleNamespace
from typing import Callable, Dict, List, Optional, Tuple

LEDGER = "Sales Board"                  # the column on the Payroll Transfers tab
SEP = "; "
_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})\b")


def _log(msg: str) -> None:
    print(msg, flush=True)


# ------------------------------------------------------------------ reads --
def _parse_mdy(v) -> Optional[dt.date]:
    s = str(v or "").strip()
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def order_lines(vals) -> List[dict]:
    """The 'NDS Order Log' tab (header first) -> [{row, rep, customer, day,
    type, device, plan}], columns by header. A row with no rep, customer or
    readable Order Date is left out."""
    if not vals:
        return []
    hdr = [str(h).strip().lower() for h in vals[0]]

    def ix(name):
        return hdr.index(name) if name in hdr else None
    ir, ic, io = ix("rep"), ix("customer"), ix("order date")
    it, idv, ip = ix("type"), ix("device"), ix("plan")
    if ir is None or ic is None or io is None:
        return []
    out = []
    for n, r in enumerate(vals[1:], start=2):
        def g(i, r=r):
            return str(r[i]).strip() if i is not None and i < len(r) else ""
        day = _parse_mdy(g(io))
        if not (g(ir) and g(ic) and day):
            continue
        out.append({"row": n, "rep": g(ir), "customer": g(ic), "day": day,
                    "type": g(it), "device": g(idv), "plan": g(ip)})
    return out


def counts(line: dict) -> bool:
    """Is this order-log line a unit on the board? The NDS CHURN tab's rule
    (Carlos 2026-11-10: tablets, watches and upgrades are not sales)."""
    from automations.nds_churn import compute as NC
    return NC.counts_as_order({"prod": "Wireless", "tn_type": line.get("type"),
                               "device": line.get("device"),
                               "package": line.get("plan"), "wireless_type": ""})


def board_rules(vals, log=_log) -> Tuple[List[dict], Optional[int]]:
    """The tab's rows (header first) -> (rules that move a sale, the 'Sales
    Board' column's 0-based index or None). Each rule is payroll's dict plus
    'ledger' (that column's text)."""
    from automations.vantura_payroll import run as VP
    if not vals:
        return [], None
    hdr = [str(h).strip().lower() for h in vals[0]]
    il = hdr.index(LEDGER.lower()) if LEDGER.lower() in hdr else None
    out = []
    for r in VP.rules_from_values(vals, log=lambda _m: None):
        if not (r["customer"] or r["sale_date"]):
            continue                     # payroll's spelling fix, not a move
        row = vals[r["row"] - 1]
        rule = dict(r)
        rule["ledger"] = (str(row[il]).strip()
                          if il is not None and il < len(row) else "")
        out.append(rule)
    return out, il


def assign(rules: List[dict], lines: List[dict]) -> Dict[int, List[dict]]:
    """{tab row: its order-log lines}. A line goes to the FIRST rule that
    matches it (payroll's order and payroll's test)."""
    from automations.vantura_payroll import run as VP
    out: Dict[int, List[dict]] = {}
    for ln in lines:
        for rule in rules:
            if VP._transfer_matches(rule, ln["rep"], ln["day"].strftime("%m/%d/%Y"),
                                    ln["customer"]):
                out.setdefault(rule["row"], []).append(ln)
                break
    return out


# ----------------------------------------------------------------- record --
def recorded(text) -> set:
    """The days a 'Sales Board' cell already accounts for: every m/d in it,
    as (month, day)."""
    out = set()
    for m, d in _DATE_RE.findall(str(text or "")):
        out.add((int(m), int(d)))
    return out


def day_label(day: dt.date) -> str:
    return "%s %d/%d" % (day.strftime("%a"), day.month, day.day)


def merge_ledger(old: str, segs: List[str], issues: List[str]) -> str:
    """The new 'Sales Board' text: the dated records already there, then
    this pass's new ones, then the open problems (undated, so the row is
    looked at again). Earlier undated problems are replaced by `issues`."""
    keep = [s.strip() for s in str(old or "").split(";") if s.strip()]
    keep = [s for s in keep if _DATE_RE.search(s)]
    out = []
    for s in keep + list(segs) + list(issues):
        if s and s not in out:
            out.append(s)
    return SEP.join(out)


# ------------------------------------------------------------------ board --
def _count(v) -> Optional[int]:
    """A day cell as a count: '' -> 0, '4' / '4.0' -> 4; a marker (X / T /
    F ...) -> None."""
    s = str(v if v is not None else "").strip()
    if not s:
        return 0
    try:
        f = float(s)
    except ValueError:
        return None
    return int(f) if f >= 0 and f == int(f) else None


def _is_formula(formulas, r: int, c: int) -> bool:
    if not formulas:
        return False
    try:
        return str(formulas[r - 1][c - 1]).startswith("=")
    except IndexError:
        return False


def _a1(r: int, c: int) -> str:
    s = ""
    while c:
        c, rem = divmod(c - 1, 26)
        s = chr(65 + rem) + s
    return "%s%d" % (s, r)


def board_week(g, target: dt.date) -> Optional[Tuple[dt.date, dt.date]]:
    """(Monday, Sunday) of the week the board's gold WE cell shows, looked
    for around `target`; None when the cell matches none of them."""
    from automations.vantura_slack_sales import run as R
    for k in (0, -1, 1, -2):
        d = target + dt.timedelta(days=7 * k)
        if R.week_ok(g, d)[0]:
            mon = d - dt.timedelta(days=d.weekday())
            return mon, mon + dt.timedelta(days=6)
    return None


def plan_sweep(rules: List[dict], by_rule: Dict[int, List[dict]], g,
               rows: Dict[str, int], target: dt.date,
               key_of: Callable, formulas=None):
    """(cells, ledger, notes) for the CLOSED days of the week the board shows.
      cells   {(row, col): new count}   board day cells to write
      ledger  {tab row: new text}       'Sales Board' cells whose text changes
      notes   [str]                     one log line per decision
    `rows` = vantura_slack_sales.campaign_rows(g, "B2B"); `key_of` =
    run.board_key; `formulas` = the board grid rendered as FORMULA or None.
    A formula is never written over, with ONE exception: the To rep's cell
    when its formula shows nothing. The Saturday / Sunday cells are WeekData
    formulas until a rep sells, and the fill itself writes over them then
    (Carlos 11/28: Amira Salas, rung Saturday under Rocco's login, is
    Fernando's -- Fernando's Saturday cell was still the formula)."""
    from automations.vantura_slack_sales import run as R
    cells: Dict[Tuple[int, int], int] = {}
    ledger: Dict[int, str] = {}
    notes: List[str] = []
    week = board_week(g, target)
    if week is None:
        notes.append("the board's WE cell is on no week near %s -- nothing moved"
                     % target.isoformat())
        return cells, ledger, notes
    mon, sun = week

    def disp(key):
        return str(R._cell(g, rows[key], R.NAME_COL)).strip() or key

    def now_val(r, c):
        return cells[(r, c)] if (r, c) in cells else _count(R._cell(g, r, c))

    for rule in rules:
        mine = by_rule.get(rule["row"]) or []
        if not mine:
            continue
        who = "row %d %s" % (rule["row"], rule["customer"] or rule["sale_date"])
        done = recorded(rule["ledger"])
        segs: List[str] = []
        issues: List[str] = []
        touched = False
        for day in sorted({ln["day"] for ln in mine}):
            if (day.month, day.day) in done:
                continue
            tag = day_label(day)
            if day < mon:
                segs.append("%s: not on this week's board -- not changed" % tag)
                notes.append("%s: %s is before the board's week -- recorded, not moved" % (who, tag))
                continue
            if day > sun or day >= target:
                notes.append("%s: %s is still open -- moves once the day closes" % (who, tag))
                continue
            col = R.day_column(g, day)
            if col is None:
                segs.append("%s: no %s column on the board -- not changed" % (tag, day.strftime("%A")))
                continue
            day_lines = [ln for ln in mine if ln["day"] == day and counts(ln)]
            if not day_lines:
                segs.append("%s: no lines that count (upgrades / tablets / watches) -- not changed" % tag)
                continue
            touched = True
            to_key = key_of(rule["to_rep"], rows, None)
            if to_key is None:
                issues.append("not moved: %s has no row on the NDS Sales Board" % rule["to_rep"])
                notes.append("%s: %s -- %s" % (who, tag, issues[-1]))
                continue
            by_from: Dict[str, int] = {}
            missing = []
            for ln in day_lines:
                fk = key_of(ln["rep"], rows, day)
                if fk is None:
                    missing.append(ln["rep"])
                else:
                    by_from[fk] = by_from.get(fk, 0) + 1
            if missing:
                issues.append("not moved: %s has no row on the NDS Sales Board"
                              % ", ".join(sorted(set(missing))))
                notes.append("%s: %s -- %s" % (who, tag, issues[-1]))
                continue
            parts = []
            for fk, units in sorted(by_from.items()):
                fr, tr = rows[fk], rows[to_key]
                if fk == to_key:
                    parts.append("nothing to move -- already on %s's row" % disp(to_key))
                    continue
                to_shows = str(R._cell(g, tr, col)).strip()
                if _is_formula(formulas, fr, col) or (
                        _is_formula(formulas, tr, col) and to_shows not in ("", "0")):
                    parts.append("not moved -- a %s cell there is a formula" % day.strftime("%A"))
                    continue
                have = now_val(fr, col)
                if not have:
                    shown = str(R._cell(g, fr, col)).strip() or "blank"
                    parts.append("not moved -- %s shows %s that day" % (disp(fk), shown))
                    continue
                n = min(units, have)
                base = now_val(tr, col) or 0          # a marker (X / T / F) is replaced
                cells[(fr, col)] = have - n
                cells[(tr, col)] = base + n
                extra = ("" if n == units else
                         " (the order log has %d; %s had %d)" % (units, disp(fk), have))
                parts.append("moved %d %s -> %s%s" % (n, disp(fk), disp(to_key), extra))
                notes.append("%s: %s %s %s->%s, %s %s->%s" % (
                    who, tag, _a1(fr, col), have, have - n, _a1(tr, col),
                    str(R._cell(g, tr, col)).strip() or "blank", base + n))
            segs.append("%s: %s" % (tag, ", ".join(parts)))
        if not segs and not touched:
            continue
        new = merge_ledger(rule["ledger"], segs, issues)
        if new != rule["ledger"]:
            ledger[rule["row"]] = new
    return cells, ledger, notes


# ------------------------------------------------------------- the fill --
def _login_key(per_rep: Dict[str, dict], rep: str) -> Optional[str]:
    """The fill's SaraPlus entry for the order log's Rep: the same words in
    any case, else the one entry whose words hold all of the rep's."""
    want = _words(rep)
    if not want:
        return None
    for k in per_rep:
        if _words(k) == want:
            return k
    hits = [k for k in per_rep if set(want) <= set(_words(k))]
    return hits[0] if len(hits) == 1 else None


def _words(s) -> List[str]:
    return "".join(ch if ch.isalnum() else " " for ch in str(s or "").lower()).split()


def adjust_per_rep(per_rep: Dict[str, dict], rules: List[dict],
                   by_rule: Dict[int, List[dict]], day: dt.date,
                   name_of: Callable[[str, Optional[dt.date]], str],
                   log=_log) -> Dict[int, str]:
    """Make `day`'s transfers inside the fill's numbers: each rule's counted
    lines come off the login's SaraPlus entry and go on an entry of the To
    Rep's own (plan() lands it on the To Rep's row, summed with any sales
    under the rep's own login). Never takes more than the login's entry
    holds. -> {tab row: the 'Sales Board' record for the day}."""
    out: Dict[int, str] = {}
    for rule in rules:
        day_lines = [ln for ln in by_rule.get(rule["row"]) or []
                     if ln["day"] == day and counts(ln)]
        if not day_lines:
            continue
        by_login: Dict[Optional[str], int] = {}
        for ln in day_lines:
            k = _login_key(per_rep, ln["rep"])
            by_login[k] = by_login.get(k, 0) + 1
        parts = []
        for k, units in by_login.items():
            if k is None:
                log("[transfers] row %d: %s's login is not in SaraPlus's numbers for %s -- not moved"
                    % (rule["row"], day_lines[0]["rep"], day_label(day)))
                continue
            have = int(per_rep[k].get("units") or 0)
            n = min(units, have)
            if not n:
                continue
            frm, to = name_of(k, day), name_of(rule["to_rep"], None)
            if frm == to:
                continue                        # the login already counts for the To Rep
            ent = dict(per_rep[k])
            ent["units"] = have - n
            ent["NL"] = max(0, int(ent.get("NL") or 0) - n)
            per_rep[k] = ent
            tgt = per_rep.setdefault(rule["to_rep"], {"Int": 0, "NL": 0, "Int Up": 0,
                                                      "Air": 0, "DTV": 0, "units": 0})
            tgt["units"] = int(tgt.get("units") or 0) + n
            tgt["NL"] = int(tgt.get("NL") or 0) + n
            parts.append("moved %d %s -> %s" % (n, frm, to))
            log("[transfers] row %d %s: %s -- %d unit(s) %s -> %s inside the fill"
                % (rule["row"], rule["customer"] or rule["sale_date"], day_label(day), n, frm, to))
        if parts:
            out[rule["row"]] = "%s: %s" % (day_label(day), ", ".join(parts))
    return out


# ------------------------------------------------------------------ write --
def load(sh=None, log=_log):
    """The tab's rules + the order log, read once per pass -> a context, or
    None (logged) when the tab cannot be used. Never raises."""
    try:
        from automations.recruiting_report.fill import open_by_key, _retry
        from automations.vantura_payroll import run as VP
        sh = sh or open_by_key(VP.SHEET_ID)
        tws = sh.worksheet(VP.TRANSFERS_TAB)
        rules, il = board_rules(_retry(tws.get_all_values), log=log)
        if not rules:
            log("[transfers] no Payroll Transfers row moves a sale -- the board is left as SaraPlus has it")
            return None
        if il is None:
            log("[transfers] the Payroll Transfers tab has no %r column -- nothing moved "
                "(it records each move so none is made twice)" % LEDGER)
            return None
        lines = order_lines(_retry(sh.worksheet(VP.ORDER_LOG_TAB).get_all_values))
        return SimpleNamespace(sh=sh, tws=tws, il=il, rules=rules, lines=lines,
                               by_rule=assign(rules, lines),
                               rule_by_row={r["row"]: r for r in rules})
    except Exception as e:  # noqa: BLE001 -- never into the fill
        log("[transfers] NOTE the Payroll Transfers tab was not read (%s: %s) -- board left as SaraPlus has it"
            % (type(e).__name__, str(e)[:120]))
        return None


def write_ledger(ctx, ledger: Dict[int, str], log=_log) -> bool:
    """Write 'Sales Board' cells (RAW). False, logged, when it fails."""
    if not ledger:
        return True
    try:
        from automations.recruiting_report.fill import _retry
        col = re.sub(r"\d", "", _a1(1, ctx.il + 1))
        _retry(ctx.tws.batch_update, [{"range": "%s%d" % (col, row), "values": [[text]]}
                                      for row, text in sorted(ledger.items())])
        for row, text in ledger.items():
            if row in ctx.rule_by_row:
                ctx.rule_by_row[row]["ledger"] = text
        return True
    except Exception as e:  # noqa: BLE001
        log("[transfers] could not write the %r column (%s: %s)" % (LEDGER, type(e).__name__, str(e)[:120]))
        return False


def sweep(ctx, *, write: bool, log=_log, now=None) -> int:
    """Move the transfers of the board week's CLOSED days that the 'Sales
    Board' column does not record yet. -> board cells written (0 on a dry
    run or when nothing is new). Never raises."""
    if ctx is None:
        return 0
    try:
        from automations.recruiting_report.fill import _retry
        from automations.vantura_nds_sara import run as N
        from automations.vantura_slack_sales import run as R
        target = N.target_day(now)
        todo = [r for r in ctx.rules
                if any(ln["day"] < target and (ln["day"].month, ln["day"].day) not in recorded(r["ledger"])
                       for ln in ctx.by_rule.get(r["row"]) or [])]
        if not todo:
            log("[transfers] nothing new to move on the board (%d row(s) checked)" % len(ctx.rules))
            return 0
        ws, g = N.load_board()
        rows = R.campaign_rows(g, N.CAMPAIGN)
        cells, ledger, notes = plan_sweep(ctx.rules, ctx.by_rule, g, rows, target, N.board_key)
        if cells:                      # never write over a formula: look before moving
            formulas = _retry(ws.get, "A1:P200", value_render_option="FORMULA")
            cells, ledger, notes = plan_sweep(ctx.rules, ctx.by_rule, g, rows, target,
                                              N.board_key, formulas=formulas)
        for n in notes:
            log("[transfers] " + n)
        for row, text in sorted(ledger.items()):
            log("[transfers] tab row %d %s -> %r" % (row, LEDGER, text))
        if not write:
            log("[transfers] DRY -- %d board cell(s) and %d tab row(s) would change"
                % (len(cells), len(ledger)))
            return 0
        before = {row: ctx.rule_by_row[row]["ledger"] for row in ledger}
        if not write_ledger(ctx, ledger, log):
            log("[transfers] nothing moved -- the record could not be written first")
            return 0
        if cells:
            try:
                _retry(ws.batch_update, [{"range": _a1(r, c), "values": [[v]]}
                                         for (r, c), v in sorted(cells.items())])
            except Exception as e:  # noqa: BLE001
                log("[transfers] board write FAILED (%s: %s) -- putting the record back"
                    % (type(e).__name__, str(e)[:120]))
                write_ledger(ctx, before, log)
                return 0
        log("[transfers] moved: %d board cell(s), %d tab row(s) recorded" % (len(cells), len(ledger)))
        return len(cells)
    except Exception as e:  # noqa: BLE001 -- never into the fill
        log("[transfers] NOTE sweep skipped (%s: %s)" % (type(e).__name__, str(e)[:160]))
        return 0


def fill_moves(ctx, per_rep: Dict[str, dict], day: dt.date, g,
               rows: Dict[str, int], log=_log) -> Dict[int, str]:
    """The day the fill is writing: make its transfers inside per_rep and
    return the 'Sales Board' cells to record BEFORE the board write (only
    rows that do not name the day yet). Never raises."""
    if ctx is None or not per_rep:
        return {}
    try:
        from automations.vantura_nds_sara import run as N
        from automations.vantura_slack_sales import run as R

        def name_of(name, d):
            key = N.board_key(name, rows, d)
            return (str(R._cell(g, rows[key], R.NAME_COL)).strip() or key) if key else name
        segs = adjust_per_rep(per_rep, ctx.rules, ctx.by_rule, day, name_of, log)
        out = {}
        for row, seg in segs.items():
            old = ctx.rule_by_row[row]["ledger"]
            if (day.month, day.day) in recorded(old):
                continue
            keep = [s.strip() for s in old.split(";") if s.strip()]
            out[row] = SEP.join(keep + [seg])
        return out
    except Exception as e:  # noqa: BLE001
        log("[transfers] NOTE not applied inside the fill (%s: %s)" % (type(e).__name__, str(e)[:160]))
        return {}
