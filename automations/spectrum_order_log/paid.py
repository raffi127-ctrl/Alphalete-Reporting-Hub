"""When each Spectrum line gets paid — the Order Log's pay sections.

Confirmed on the call with SCI (Mithun Menon + Alexandra Starzyk), Raf, Dylan
and Eve, 2026-12-21:

  * Charter's DD pays by SALE date, 2 weeks in arrears: the DD on Wednesday
    W pays every sale up to the Saturday W - 11 that has USAGE, is still
    active, and was not paid in an earlier DD. One DD carries 4-5 weeks of
    sales (usage that comes late is paid in a later DD, never lost).
  * Credico processes commissions on Tuesday (Monday on holiday weeks). Raf:
    "leave out Monday for now, assume that Monday doesn't get paid out" —
    usage has to be there by the SUNDAY before the DD (W - 3).
  * Say "usage", not "activation" (Dylan / Raf).

SCI has no usage DATE yet (only the Usage Ind flag; they asked Charter for
it). Until then a line with usage and not paid yet is placed in the NEXT DD
that has not come out, never earlier than its own sale week's DD. "Paid"
comes from the DDs themselves: the "Raw Spectrum" tab (Credico's
CommissionDetail, untouched) of each weekly RH workbook.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

BASE_ITEM = "ISOFee"          # the line's own commission (bonuses ride on it)
RAW_TAB = "Raw Spectrum"
NO_USAGE_WORDS = ("no", "false", "n", "0", "")


def sale_saturday(d: dt.date) -> dt.date:
    """The Saturday that closes the Sun-Sat week holding d."""
    return d + dt.timedelta(days=(5 - d.weekday()) % 7)


def first_dd(sale: dt.date) -> dt.date:
    """The first DD (Wednesday) a sale can be in: its week's Saturday + 11."""
    return sale_saturday(sale) + dt.timedelta(days=11)


def usage_cutoff(dd: dt.date) -> dt.date:
    """Last day usage counts for this DD — the Sunday before (Raf 12/21)."""
    return dd - dt.timedelta(days=3)


def has_usage(v) -> bool:
    """Usage Ind -> bool. SCI writes 'Usage' / 'No Usage' (the dashboard's
    own filter); true/false and yes/no are read the same way."""
    s = " ".join(str(v or "").lower().split())
    return not (s in NO_USAGE_WORDS or s.startswith("no ") or s.startswith("no_"))


def _norm(s) -> str:
    return re.sub(r"\s+", "", str(s or "")).lower()


def _cat(s) -> str:
    s = str(s or "").lower()
    return "mobile" if "mobile" in s else ("internet" if "internet" in s else s.strip())


def _account(ext) -> str:
    """'8260130043175747M~2026~1116' -> '8260130043175747' (mobile = +M)."""
    return str(ext or "").split("~", 1)[0].strip().rstrip("Mm")


class Paid:
    """Base (ISOFee) lines already paid, by DD date, matched one-to-one."""

    def __init__(self):
        self.lines: list = []          # dicts: dd, cat, ext, app, acct, used
        self.dds: set = set()          # DD dates that are already out
        self.by: dict = defaultdict(list)

    def add_dd(self, dd: dt.date, head: list, rows: list) -> int:
        """Credico CommissionDetail rows of one DD. Returns base lines kept."""
        ix = {str(h).strip(): i for i, h in enumerate(head)}

        def g(r, k):
            i = ix.get(k)
            return "" if i is None or i >= len(r) or r[i] is None else r[i]

        self.dds.add(dd)
        n = 0
        for r in rows:
            if str(g(r, "CommissionItem")).strip() != BASE_ITEM:
                continue
            try:
                if float(g(r, "TransAmt") or 0) <= 0:       # clawback / reversal
                    continue
            except (TypeError, ValueError):
                pass
            line = {"dd": dd, "cat": _cat(g(r, "ProductCategory")),
                    "ext": _norm(g(r, "ExternalID")), "app": _norm(g(r, "AppID")),
                    "acct": _account(g(r, "ExternalID")), "used": False}
            self.lines.append(line)
            for key in self._keys(line):
                self.by[key].append(line)
            n += 1
        return n

    @staticmethod
    def _keys(x):
        out = []
        if x["ext"]:
            out.append(("ext", x["ext"]))
        if x["app"]:
            out.append(("app", x["app"], x["cat"]))
        if x["acct"]:
            out.append(("acct", x["acct"], x["cat"]))
        return out

    def match(self, rec: dict):
        """(DD date, how) if this order-log line was paid, else (None, None).
        External ID first (one per line), then App ID / account + product
        type. Each paid line is used once, so 3 mobile lines on one account
        need 3 paid lines."""
        me = {"ext": _norm(rec.get("_ext")), "app": _norm(rec.get("Order #")),
              "acct": _account(rec.get("Account Number")),
              "cat": _cat(rec.get("Product Type"))}
        for key in self._keys(me):
            for line in self.by.get(key, ()):
                if not line["used"]:
                    line["used"] = True
                    return line["dd"], key[0]
        return None, None

    def unmatched(self) -> int:
        return sum(1 for x in self.lines if not x["used"])


# ------------------------------------------------------------ sections
PAID, PAY, WAITING, PENDING, CANCELED = "paid", "pay", "waiting", "pending", "canceled"
# Not active = not paid (Alexandra 12/21).
# WAITING = only the customer's usage is missing, the rep can push it:
# 'Pending Usage', or 'Installed' with no usage. PENDING = still on Spectrum's
# side: 'Pending' / 'Submitted' (Eve 12/22: two sections, one under the other).
USAGE_STATUSES = ("installed", "pending usage")
GONE = ("canceled", "cancelled", "disconnect", "disconnected")


def place(rec: dict, paid: Paid, today: dt.date):
    """(kind, DD date or None) for one line:
      paid      -> it was in that DD
      pay       -> expected in that DD (has usage, active, not paid yet)
      waiting   -> installed / 'Pending Usage': the customer has to use it
      pending   -> 'Pending' / 'Submitted': still with Spectrum
      canceled  -> canceled and never paid
    """
    from automations.spectrum_order_log.run import _parse_date

    dd, _ = paid.match(rec)       # call once per line: a match is used up
    if dd:
        return PAID, dd
    st = str(rec.get("Status") or "").strip().lower()
    if st in GONE:
        return CANCELED, None
    if st not in USAGE_STATUSES:
        return PENDING, None
    if st != "installed" or not has_usage(rec.get("Usage")):
        return WAITING, None
    sale = _parse_date(rec.get("Sale Date"))
    if not sale:
        return WAITING, None
    return PAY, next_dd(sale, paid, today)


def next_dd(sale: dt.date, paid: Paid, today: dt.date) -> dt.date:
    """The DD a line with usage lands in: its own week's DD, or — when that one
    is already out and did not pay it — the next DD that has not come out.
    With no DD read at all, a DD already past moves up to the coming one."""
    dd = first_dd(sale)
    newest = max(paid.dds) if paid.dds else today - dt.timedelta(days=1)
    while dd <= newest:
        dd += dt.timedelta(days=7)
    return dd


def place_all(recs: list, paid: Paid, today: dt.date) -> dict:
    """rec['_pay'] = (kind, DD) on every line, paid matches first so an earlier
    line can't take a later one's paid line. Returns counts for the log."""
    counts: dict = defaultdict(int)
    for rec in recs:
        rec["_pay"] = place(rec, paid, today)
        k, dd = rec["_pay"]
        counts[f"{k} {dd:%m/%d}" if dd else k] += 1
    print(f"  pay sections: {dict(sorted(counts.items()))}; DD base lines not "
          f"found in the log: {paid.unmatched()} of {len(paid.lines)}", flush=True)
    return counts


def print_status_check(recs: list, today: dt.date) -> None:
    """Counts per status: how many lines have a past / future / no install
    date, and usage. SCI never defined 'Submitted' / 'Pending' / 'Pending
    Usage'; this shows whether the section titles hold. Counts only."""
    from automations.spectrum_order_log.run import _parse_date

    c: dict = defaultdict(lambda: defaultdict(int))
    for r in recs:
        d = _parse_date(r.get("Install Date"))
        t = c[str(r.get("Status") or "?")]
        t["none" if not d else ("past" if d <= today else "future")] += 1
        t["usage"] += has_usage(r.get("Usage"))
    for st, t in sorted(c.items()):
        print(f"  STATUS CHECK {st}: install date past={t['past']} future={t['future']} "
              f"none={t['none']}; with usage={t['usage']}", flush=True)


def sample_reps(recs: list, n: int = 4) -> list:
    """Up to n reps that between them show every kind of section (paid, to be
    paid, waiting for usage, pending, canceled) — Eve 12/21: a sample with 3-4 varied
    people, not all ~40. Greedy: the rep adding the most new kinds first,
    ties to the rep with more DD dates, then fewer lines (easier to read)."""
    per: dict = defaultdict(lambda: {"kinds": set(), "dds": set(), "n": 0})
    for r in recs:
        rep = str(r.get("Rep") or "").strip()
        if not rep or "_pay" not in r:
            continue
        k, dd = r["_pay"]
        per[rep]["kinds"].add(k)
        if dd:
            per[rep]["dds"].add((k, dd))
        per[rep]["n"] += 1
    chosen, have, have_dd = [], set(), set()
    while len(chosen) < n and len(chosen) < len(per):
        best = max((p for p in per if p not in chosen), key=lambda p: (
            len(per[p]["kinds"] - have), len(per[p]["dds"] - have_dd),
            -per[p]["n"], p))
        chosen.append(best)
        have |= per[best]["kinds"]
        have_dd |= per[best]["dds"]
    return chosen


# ------------------------------------------------------------ the DDs
def load(program_start: dt.date) -> Paid:
    """Every RH workbook from the Spectrum start on (live folder + Raf's 2026
    archive), its 'Raw Spectrum' tab -> Paid. Needs the raffi127 Drive token
    (commission_sheet.drive_auth) and the Sheets token: Lucy 1 / Lucy 4."""
    from automations.commission_sheet import config as C
    from automations.commission_sheet.archive import _FOLDER_MIME, _list
    from automations.commission_sheet.drive_auth import service
    from automations.commission_sheet.newweek import _SHEET_MIME, _week_of
    from automations.recruiting_report.fill import open_by_key

    svc = service()
    files = _list(svc, C.COMMISSION_FOLDER_ID) + _list(svc, C.ARCHIVE_FOLDER_ID)
    for f in list(files):
        if f["mimeType"] == _FOLDER_MIME and f["name"].strip() in {
                str(program_start.year), str(program_start.year + 1)}:
            files += _list(svc, f["id"])
    paid, seen = Paid(), set()
    for f in files:
        if f["mimeType"] != _SHEET_MIME or f["id"] in seen:
            continue
        week = _week_of(f)
        if not week or week < program_start:
            continue
        seen.add(f["id"])
        try:
            vals = open_by_key(f["id"]).worksheet(RAW_TAB).get_values()
        except Exception as e:  # noqa: BLE001 — no Spectrum that week
            print(f"  paid: {f['name']}: no '{RAW_TAB}' ({type(e).__name__})", flush=True)
            continue
        hi = next((i for i, r in enumerate(vals[:5]) if "AgentName" in r), None)
        if hi is None:
            continue
        head, rows = vals[hi], vals[hi + 1:]
        # Credico's CommissionWeek is the PAY week ('Dec 13 - Dec 19 2026' on
        # RH 12.13.26 = the DD of Wed 12/16, paying sales through 12/5) --
        # dry run 12/21: reading it as the sale week put every DD a week late.
        sat = _commission_saturday(head, rows) or week + dt.timedelta(days=6)
        dd = sat - dt.timedelta(days=3)
        n = paid.add_dd(dd, head, rows)
        print(f"  paid: {f['name'].strip()} -> DD {dd:%m/%d}: {n} base line(s)", flush=True)
    return paid


def _commission_saturday(head, rows):
    """Saturday from CommissionWeek ('840: Nov 29 - Dec 5 2026')."""
    if "CommissionWeek" not in head:
        return None
    i = head.index("CommissionWeek")
    for r in rows:
        m = re.search(r"-\s*([A-Za-z]{3})\s+(\d+)\s+(\d{4})", str(r[i] if i < len(r) else ""))
        if m:
            return dt.datetime.strptime(" ".join(m.groups()), "%b %d %Y").date()
    return None
