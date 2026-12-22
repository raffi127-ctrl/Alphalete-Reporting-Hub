"""Weekly sums by Daily Expenses category — read-only, for other reports.

The Daily Expenses tab only starts 2026-11-23 (run.START). For weeks before that, the bank (Tiller)
lines are sorted with the SAME logic the tab run uses (classify + the learned categories/names on the
tab + the merchant rules in the memory tab), so older weeks follow today's rules too. From START on,
the tab itself is the source (hand edits win).

Maud 2026-12-17: RAF PNL (NEW) 'Local Office Expenses' must match the tab's 'Local Office' row, and
Indeed on RAF PNL (NEW) + NEW Focus Report comes from here ('Recruiting' Indeed lines -- 1909 Indeed
is other owners' money and sits under 'Money Sent to owners Not Security', so it is left out).

    from automations.raf_daily_expenses import weekly
    lines = weekly.lines(gc, since=dt.date(2026, 8, 10))   # {WE (Sunday): [(card, name, amount, category)]}
    weekly.indeed(lines)                                    # {WE: Indeed total}
Writes nothing.
"""
from __future__ import annotations

import datetime as dt

from automations.raf_daily_expenses import classify as C
from automations.raf_daily_expenses import run as R


def _we(d: dt.date) -> dt.date:
    return d + dt.timedelta(days=6 - d.weekday())


class _Capture:
    """Stands in for the worksheet so R.realign() works on a copy: reads go through, the write is kept here."""
    def __init__(self, ws):
        self.ws, self.values = ws, None

    def get(self, *a, **k):
        return self.ws.get(*a, **k)

    def update(self, range_name=None, values=None, **k):
        self.values = values


def _aligned(ws, rows, tiller):
    """The list with its hidden I:K (Tiller id, auto category, merchant key) back on the right rows --
    a hand sort can move A:H without them, which would teach the wrong categories. In memory only;
    the tab's own run fixes the tab itself."""
    cap = _Capture(ws)
    R.realign(cap, tiller)
    if cap.values is None:
        return rows
    return [list(r)[:8] + [""] * (8 - len(list(r)[:8])) + list(cap.values[i]) if i < len(cap.values) else list(r)
            for i, r in enumerate(rows)]


def lines(gc, since: dt.date) -> dict:
    """{week-ending Sunday: [(card, name, amount, category)]} from `since` to today."""
    start = dt.date.fromisoformat(R.START)
    sh = gc.open_by_key(R.RAF)
    ws = sh.worksheet(R.TAB)
    rows = R.read_list(ws) or []
    tiller, _ = R.pull_tiller(gc)
    rows = _aligned(ws, rows, tiller)
    out: dict = {}
    for r in rows:                                    # the tab: from START on
        r = list(r) + [""] * 8
        if not isinstance(r[5], (int, float)) or not isinstance(r[3], (int, float)):
            continue
        d = R.serial_date(r[5])
        if d >= start and d >= since:
            out.setdefault(_we(d), []).append((str(r[1]), str(r[2]), float(r[3]), str(r[4]).strip()))
    if since >= start:
        return out
    # before the tab: sort the bank lines the way run.main() does for new rows
    until = start - dt.timedelta(days=1)
    raw = {str(t["tid"]): f"{t['acct4']}|{R.pkey(t['full'], None)}" for t in tiller if t["tid"] and R.pkey(t["full"], None)}
    teach, names = R.learned(rows, raw), R.learned_names(rows, raw)
    rules, nrules = R.mem_rules(sh), R.mem_name_rules(sh)
    full = {str(t["tid"]): t["full"] for t in tiller if t["tid"]}
    seen = {k for r in rows for k in [*R._keys(r, raw), R.zelle_key(r[1], str(r[2]))] if k}
    old = {k: R.OLD_NAMES.get(v, v) for k, v in R.mem_read(sh)["cat"].items()}
    acct2card = {v[0]: k for k, v in R.CARDS.items()}
    for x in C.classify(tiller, C.history(sh), since, until):
        if x["acct"] not in acct2card:
            continue
        d = dt.date.fromisoformat(x["date"])
        if not (since <= d <= until):
            continue
        cat = R.category(C.settle(x))
        if not cat:
            continue
        card = acct2card[x["acct"]]
        m = R.merchant(x)
        has, nm = R.rule_name(nrules, card, -x["amt"], m, x["desc"], full.get(str(x["tid"]), ""))
        mk, rk = f"{card}|{R.pkey(nm or m)}", raw.get(str(x["tid"]), "")
        if card == R.PROMO_CARD and mk not in seen and rk not in seen and cat not in (R.REC, R.PAY_CAT):
            cat = R.PROMO
        cat = teach.get(rk) or teach.get(mk) or teach.get(R.zelle_key(card, m)) \
            or old.get(f"{card}|{R.pkey(m)[:30].strip()}") or cat
        if not {mk, rk, R.zelle_key(card, m)} & seen:
            cat = R.rule_cat(rules, card, m, x["desc"], full.get(str(x["tid"]), "")) or cat
        m = nm or (m if has else names.get(mk) or names.get(rk) or m)
        out.setdefault(_we(d), []).append((card, m, round(-x["amt"], 2), cat))
    return out


def total(lines_by_week: dict, category: str) -> dict:
    """{WE: sum of one category}."""
    c = category.strip().lower()
    return {we: round(sum(a for _, _, a, k in ls if k.lower() == c), 2) for we, ls in lines_by_week.items()}


def indeed(lines_by_week: dict) -> dict:
    """{WE: Indeed under 'Recruiting'} (1909 Indeed is filed elsewhere, so it is not counted)."""
    return {we: round(sum(a for _, n, a, k in ls if k == R.REC and "INDEED" in n.upper()), 2)
            for we, ls in lines_by_week.items()}
