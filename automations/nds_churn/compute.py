"""NDS churn math -- the LUCY CHURN rules (vantura_churn.compute) run over the
NDS-SN (RES-ATT-OOF) ORDERLOG export, Owner & Office = CARLOS HIDALGO.

Same counting as the B2B report, by design (Carlos 2026-11-09: "see if we
can make the same report"):
  * churn units = DISTINCT lines (per product) ACTIVATED in the last 30 days,
    by activation ("posted") date; a unit churned when its status is
    Disconnected. Products: Wireless / Air / Internet (Internet stays for
    the tab's shape; NDS sells wireless + Internet Air).
  * WIRELESS COUNTS PORT LINES ONLY (spe.TN Type == port) -- that is what
    Smart Circle's own NDS CHURNRATES view counts as "Activated SPE/SP":
    proven 2026-11-09, ours 17/136 became its 16/126 the moment upgrades
    (5), tablet/wearable "new" lines (4) and one untyped line were left
    out, rep by rep. Those lines are counted separately (summary
    'excluded') and named on the status line; they are not churn base.
  * the rolloff tables (class_tables, 2026-11-15: "let's make into tables
    one for wireless no BYODs, BYODs, & airs") = one table per box row --
    Non-BYOD / BYODs / Air -- one row per account (+ BAN
    when the export carries one) and activation day, soonest to fall off first; the row shows
    the line type and footprint ("port · OOF") where LUCY CHURN showed
    CRU/IRU ("there's not going to be CRU or IRU"). The NDS ORDERLOG export
    has NO disconnect-reason or non-pay column (the B2B one did), so a
    reason cannot come from this source.
  * activation rates (office + per rep) = the Activation Rate by Rep rule on
    the NDS Metrics thread: sold by ORDER-date age (0-30 / 31-60 days),
    activated = Posted now or Disconnected (it was active before it fell).
  * wireless split BYOD vs Non-BYOD (Package / device / installment cell says
    BYOD) because the SOW tiers them separately (comp.py).
Column names are resolved by header text (exact, then prefix), never by
position; `probe()` prints the mapping. Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import collections
import datetime as dt
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.nds_churn import comp

OWNER_TOKENS = ("CARLOS", "HIDALGO")
PRODUCT_ORDER = ["Wireless", "Air", "Internet"]
DISCONNECTED = ("disconnected",)
ACTIVATED = ("posted", "disconnected")        # Disconnected was active first
WINDOW_DAYS = 30
BUCKETS = ("0-30", "31-60")

# key -> header candidates, most specific first. Resolved exact (normalised)
# first, then by prefix; a prefix hit on a "... Date" header is refused unless
# the candidate itself says "date" ("dtr status" must not land on "DTR Status
# Date").
FIELDS = {
    "owner": ("owner & office", "owner name", "owner"),
    "rep": ("rep",),
    "customer": ("customer name",),
    "order_date": ("sp.order date (copy)", "sp.order date", "order date"),
    "spm": ("sp.spm number", "spm number"),
    "ban": ("spe.account ban", "account ban"),
    "product": ("product type (broken out)", "product type (broken out lvl 3)",
                "product type", "product"),
    "status": ("dtr status (enriched)", "dtr status", "spe.status",
               "order status"),
    "status_date": ("dtr status date", "status date"),
    "posted": ("spe.dtr posted date (copy)", "spe.dtr posted date",
               "dtr posted date", "activatoin date (order log)",
               "activation date (order log)", "dtr active date",
               "activation date", "dtr first available"),
    "spe": ("spe.name",),
    "tn": ("spe.tn",),
    "tn_type": ("spe.tn type", "tn type"),
    # Device Description BEFORE a bare 'device': is_byod is calibrated on its
    # ' - <size> - <colour>' retail names (11/28), and SCI's 12/1/26 layout
    # renames D2D's spe.Phone to 'Device', which would otherwise win the exact
    # match on an export carrying both. spe.Phone (D2D) still wins first.
    "device": ("spe.phone", "device description", "device", "phone"),
    "wireless_ip": ("wireless installment plan", "wireless ip"),
    "wireless_type": ("spe.wireless type", "wireless type"),
    "abp": ("auto bill pay", "abp"),
    "reason": ("disconnect reason (consolidated)", "disconnect reason"),
    "package": ("package",),
    "ported_from": ("ported from",),
    "if_oof": ("if/oof",),
    "nonpay_days": ("non pmt days to rolloff",),
    "measure": ("measure names",),
}
REQUIRED = ("owner", "rep", "customer", "order_date", "product", "status",
            "posted")


def _norm(s) -> str:
    return " ".join(str(s or "").lower().split())


def find_col(header: List[str], cands) -> Optional[int]:
    norm = [_norm(h) for h in header]
    for c in cands:
        c = _norm(c)
        if c in norm:
            return norm.index(c)
    for c in cands:
        c = _norm(c)
        hits = [i for i, h in enumerate(norm)
                if h.startswith(c) and ("date" in c or not h.endswith("date"))]
        if hits:
            return hits[0]
    return None


def parse_date(v) -> Optional[dt.date]:
    if v in (None, ""):
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    s = str(v).strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y", "%m-%d-%Y"):
        try:
            return dt.datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        return dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    return None


def fmt_date(d: Optional[dt.date]) -> str:
    return f"{d.month}/{d.day}/{d.year}" if d else ""


def product_of(label: str) -> Optional[str]:
    u = (label or "").upper()
    if "AIR" in u:
        return "Air"
    if "WIRELESS" in u:
        return "Wireless"
    if "INTERNET" in u:
        return "Internet"
    return None


def is_byod(rec: dict) -> bool:
    """BYOD = the customer's own phone, judged the way Smart Circle's Tableau
    judges it -- by the PHONE (Carlos 2026-11-28: "lets mark those like
    tableau has them"). The Device Description decides: 'BYOD' or a bare
    model code ('XT2215-1', 'SM-G991U BYO', 'iPhone 8 Plus (...)') is the
    customer's phone; a retail name with ' - <size> - <colour>' ('iPhone 18
    Pro - 256GB - Black') is a new phone from AT&T. Only a line with no
    device text falls back to the Wireless Installment Plan ('BYOD' vs
    'Next36 ...'; 'Pending' until the line is active) or the package.

    Until 11/28 the plan field came FIRST and the device only judged pending
    lines. That day Tableau's Non-BYOD 0-30 read 31/233 and ours 25/228:
    Beth Childs (4 new Galaxy S26 / iPhone 18 Pro) and Vanessa Medina (2 new
    Galaxy A17) carried 'BYOD' in the plan field (paid in full, likely),
    and Kenny Nguyen's own phone carried a Next36 plan -- the deposit paid
    that line as 'BYOD - Port' $188. By the device every line splits exactly
    as Tableau's view (Non-BYOD 31/233, BYOD 10/138)."""
    dev = str(rec.get("device") or "").strip()
    if dev:
        return "BYOD" in dev.upper() or " - " not in dev
    ip = str(rec.get("wireless_ip") or "").strip().upper()
    return "BYOD" in ip or "BYOD" in str(rec.get("package") or "").upper()


# ------------------------------------------------------------------ load ----

def read_rows(path: Path) -> List[List[str]]:
    """The export as a cell grid. The Tableau .csv endpoint writes a comma
    file; a giant Notes cell must not kill the parse."""
    import csv
    csv.field_size_limit(10_000_000)
    raw = Path(path).read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-16", "utf-8", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise RuntimeError(f"cannot decode {path}")
    delim = "\t" if text.count("\t") > text.count(",") else ","
    return list(csv.reader(text.splitlines(), delimiter=delim))


def load_owner_lines(path: Path, log=print, owner_tokens=OWNER_TOKENS
                     ) -> Tuple[List[str], Dict[str, Optional[int]],
                                List[dict]]:
    """-> (header, field index map, line records on Carlos's owner). The
    export is long-format (one row per Measure Name); only the 'Unit Count'
    measure is kept so each line appears once (nds_metrics.load_crew's rule)."""
    rows = read_rows(path)
    hdr_i = next((i for i, r in enumerate(rows)
                  if any(_norm(c) == "rep" for c in r)), None)
    if hdr_i is None:
        raise RuntimeError("no header row with a 'Rep' column in the export")
    header = [str(h or "").strip() for h in rows[hdr_i]]
    data = rows[hdr_i + 1:]
    ix = {k: find_col(header, cands) for k, cands in FIELDS.items()}
    missing = [k for k in REQUIRED if ix[k] is None]
    if missing:
        raise RuntimeError(f"export is missing {missing}; header = {header}")
    i_mn = ix["measure"]
    if i_mn is not None:
        measures = sorted({str(r[i_mn]).strip() for r in data if len(r) > i_mn})
        keep = next((m for m in measures if "unit count" in m.lower()),
                    measures[0] if measures else "")
        before = len(data)
        data = [r for r in data if len(r) > i_mn and str(r[i_mn]).strip() == keep]
        log(f"[nds_churn] long-format export: kept {keep!r} ({before} -> {len(data)})")
    out = []
    i_owner = ix["owner"]
    for r in data:
        if len(r) <= i_owner:
            continue
        owner = str(r[i_owner]).upper()
        if not all(t in owner for t in owner_tokens):
            continue
        out.append(_record(r, ix))
    log(f"[nds_churn] {len(out)} line(s) on Carlos's owner "
        f"({len(data)} in the export)")
    return header, ix, out


def _record(r: Sequence[str], ix: Dict[str, Optional[int]]) -> dict:
    rec = {k: ("" if i is None or i >= len(r) else str(r[i]).strip())
           for k, i in ix.items()}
    rec["order_date"] = parse_date(rec["order_date"])
    rec["posted"] = parse_date(rec["posted"])
    rec["status_date_d"] = parse_date(rec["status_date"])
    rec["prod"] = product_of(rec["product"])
    rec["byod"] = is_byod(rec)
    return rec


def records_from_rows(header: Sequence[str], rows: Sequence[Sequence[str]]) -> List[dict]:
    """load_owner_lines' line records from rows someone else already loaded
    and filtered (nds_metrics' crew rows of the same NDS-SN export)."""
    header = [str(h or "").strip() for h in header]
    ix = {k: find_col(header, cands) for k, cands in FIELDS.items()}
    return [_record(r, ix) for r in rows]


def _line_key(ln: dict):
    return ln["spe"] or (ln["spm"], ln["tn"], ln["customer"], ln["product"])


PORT = "port"
# Device words that mark a non-phone line whatever its TN type says (2026-11-09:
# Andrew De La Torre's ported iPad sat in our port count and not in Smart
# Circle's -- a tablet is not a voice line even when its number ported).
_NON_PHONE_WORDS = ("ipad", "tablet", " tab ", "tab a", "galaxy tab", "watch",
                    "ultra 2", "wearable", "nighthawk", "hotspot")
_NON_PHONE_TYPES = ("tablet", "wearable", "watch", "hotspot", "data", "connected")
# Samsung model codes with no word in them (2026-11-16: two BYOD "SM-X238U" --
# a Galaxy Tab A9+ typed "Phone" -- sat in Esmeralda Gonzalez's churn and not
# in Smart Circle's). SM-X/T/P = Galaxy Tab, SM-R = Galaxy Watch; phones are
# SM-S/G/A/F/N and stay phones.
_NON_PHONE_MODEL_RE = re.compile(r"\bsm-[xtpr]\d{3}", re.I)


def is_non_phone(ln: dict) -> bool:
    """A tablet / wearable / hotspot line whatever its TN type says: the
    wireless type or the device / package words say so."""
    wt = (ln.get("wireless_type") or "").strip().lower()
    blob = " %s %s " % ((ln.get("device") or "").lower(), (ln.get("package") or "").lower())
    return (any(w in wt for w in _NON_PHONE_TYPES)
            or any(w in blob for w in _NON_PHONE_WORDS)
            or bool(_NON_PHONE_MODEL_RE.search(blob)))


def line_kind(ln: dict) -> str:
    """'port' (a voice port line -- the churn base), 'upgrade', 'new'
    (add-a-line, on NDS mostly tablets / wearables), 'device' (a tablet or
    wearable even though its number ported) or 'untyped'."""
    t = (ln.get("tn_type") or "").strip().lower()
    if t == PORT and is_non_phone(ln):
        return "device"
    return t if t in (PORT, "upgrade", "new") else "untyped"


def counts_as_order(ln: dict) -> bool:
    """Carlos 2026-11-10: "tablets watches and upgrades we should not count
    towards pending orders or activations". A wireless line that is an
    upgrade or a tablet / wearable / hotspot is not an order on the
    activation rate or the pending count; phones (ported or new-number),
    Air and Internet are. The churn base (churn_units) is narrower still:
    port phone lines only, Smart Circle's rule."""
    if ln.get("prod") != "Wireless":
        return True
    t = (ln.get("tn_type") or "").strip().lower()
    return t != "upgrade" and not is_non_phone(ln)


def excluded_orders(lines: List[dict], today: dt.date) -> Dict[str, int]:
    """Lines sold in the 0-30 window that counts_as_order drops, by kind
    ('upgrade' / 'device'), for the log and the tab note."""
    out: Dict[str, int] = collections.Counter()
    for ln in lines:
        od = ln["order_date"]
        if not od or not (0 <= (today - od).days <= WINDOW_DAYS):
            continue
        if counts_as_order(ln):
            continue
        t = (ln.get("tn_type") or "").strip().lower()
        out["upgrade" if t == "upgrade" else "device"] += 1
    return dict(out)


def churn_units(lines: List[dict], today: dt.date, days: int = WINDOW_DAYS,
                ports_only: bool = True) -> List[dict]:
    """Distinct activated lines in the window. Wireless keeps port lines only
    unless ports_only=False (the excluded kinds are reported by
    excluded_units)."""
    cutoff = today - dt.timedelta(days=days)
    seen, units = set(), []
    for ln in lines:
        p = ln["prod"]
        if not p or not ln["posted"] or ln["posted"] < cutoff or ln["posted"] > today:
            continue
        if ports_only and p == "Wireless" and line_kind(ln) != PORT:
            continue
        key = (p, _line_key(ln))
        if key in seen:
            continue
        seen.add(key)
        units.append(ln)
    return units


def excluded_units(lines: List[dict], today: dt.date) -> Dict[str, int]:
    """Activated wireless lines in the window that are NOT churn base, by
    kind: {'upgrade': n, 'new': n, 'untyped': n}."""
    out: Dict[str, int] = collections.Counter()
    for u in churn_units(lines, today, ports_only=False):
        if u["prod"] == "Wireless" and line_kind(u) != PORT:
            out[line_kind(u)] += 1
    return dict(out)


def churn_summary(lines: List[dict], today: dt.date) -> dict:
    base = {p: 0 for p in PRODUCT_ORDER}
    disc = {p: 0 for p in PRODUCT_ORDER}
    split = {"byod": {"base": 0, "disc": 0}, "non_byod": {"base": 0, "disc": 0}}
    for u in churn_units(lines, today):
        dead = u["status"].lower() in DISCONNECTED
        base[u["prod"]] += 1
        if dead:
            disc[u["prod"]] += 1
        if u["prod"] == "Wireless":
            s = split["byod" if u["byod"] else "non_byod"]
            s["base"] += 1
            if dead:
                s["disc"] += 1
    return {"base": base, "disc": disc, "split": split,
            "excluded": excluded_units(lines, today),
            "base_total": sum(base.values()), "disc_total": sum(disc.values())}


def unmapped_products(lines: List[dict], today: dt.date) -> Dict[str, int]:
    cutoff = today - dt.timedelta(days=WINDOW_DAYS)
    c: Dict[str, int] = collections.Counter()
    for ln in lines:
        if ln["prod"] is None and ln["posted"] and ln["posted"] >= cutoff:
            c[ln["product"] or "(blank)"] += 1
    return dict(c)


def _join_uniq(vals, sep=" / "):
    seen, out = set(), []
    for v in vals:
        v = (v or "").strip()
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return sep.join(out)


_ABBR = {"Wireless": "W", "Internet": "INT", "Air": "AIR"}


def rolloff_groups(lines: List[dict], today: dt.date) -> List[dict]:
    """Every box-row disconnect in the 0-30 window (box_class, not ports
    only -- the list follows the box, Carlos 2026-11-10), one group per box
    row + account (BAN, else customer) + ACTIVATION DAY, soonest fall-off
    first ACROSS the rows, then customer. Each group: cls, customer, ban,
    posted, falloff, days_left, lines, rep, order_date, disc_date, kind
    ("port · OOF"), acct_lines ("4 (3W · 1AIR)"), device ("BYOD" or the
    phone), product.

    The activation day is part of the key since 2026-12-10. Until then an
    account was one row dated by its FIRST line to activate, so lines that
    went active days later were shown falling off with it: 9 of 22 lines that
    day (an account with one line activated 11/16 and four 11/21 had all five
    leaving 12/16), and the churn-after-rolloff columns dropped too early."""
    groups: Dict[tuple, List[dict]] = collections.defaultdict(list)
    for u in churn_units(lines, today, ports_only=False):
        cls = box_class(u)
        if cls is None or u["status"].lower() not in DISCONNECTED:
            continue
        groups[(cls, u["customer"], u["ban"], u["posted"])].append(u)

    acct: Dict[tuple, Dict[str, set]] = collections.defaultdict(
        lambda: collections.defaultdict(set))
    for ln in lines:
        if ln["prod"]:
            k = ln["ban"] or ln["customer"]
            acct[k][_ABBR.get(ln["prod"], "OTH")].add(_line_key(ln))

    def _acct_lines(ban, customer) -> str:
        prods = acct.get(ban or customer)
        if not prods:
            return ""
        parts = [f"{len(prods[k])}{k}" for k in ("W", "INT", "AIR", "OTH")
                 if prods.get(k)]
        return f"{sum(len(v) for v in prods.values())} ({' · '.join(parts)})"

    def _device(g) -> str:
        if g["byod"]:
            return "BYOD"
        return g["device"] or g["package"]

    out = []
    for (cls, customer, ban, posted), grp in sorted(groups.items(), key=lambda kv: (kv[0][3], kv[0][1])):
        falloff = posted + dt.timedelta(days=WINDOW_DAYS)
        out.append({
            "cls": cls, "customer": customer, "ban": ban,
            "posted": posted, "falloff": falloff,
            "days_left": (falloff - today).days, "lines": len(grp),
            "rep": _join_uniq(g["rep"] for g in grp),
            "order_date": min((g["order_date"] for g in grp if g["order_date"]),
                              default=None),
            "disc_date": min((g["status_date_d"] for g in grp if g["status_date_d"]),
                             default=None),
            "kind": _join_uniq(f"{line_kind(g)} · {g['if_oof']}".strip(" ·")
                               for g in grp),
            "acct_lines": _acct_lines(ban, customer),
            "device": _join_uniq(_device(g) for g in grp),
            "product": grp[0]["prod"],
        })
    return out


# The three rolloff tables, in box order (Carlos 2026-11-15: "let's make
# into tables one for wireless no BYODs, BYODs, & airs"). Internet (fiber)
# has no table, as it had no place in the old "All Orders" list either.
TABLE_CLASSES = ("wireless", "byod", "air")
# "Non-BYOD" since 12/10 (Carlos: "Instead of calling it all wireless on the
# churn table let's call it non-BYOD") -- Tableau's own name for the filter.
TABLE_TITLES = {"wireless": "NON-BYOD", "byod": "BYODs", "air": "AIR"}
ALL_ORDERS_SCOPE = ("wireless", "byod", "air")      # = the box's All Orders row
# Row layout of a table (sheet.LIST_HEADERS names the columns): the two
# churn-after columns sit at +3 (All Orders %) and +4 (the table's own %).
T_LINES, T_ALL_PCT, T_OWN_PCT, T_CUSTOMER, T_DISC_DATE = 2, 3, 4, 5, 9


def pct_after(groups: List[dict], scope, falloff: dt.date, base: int
              ) -> Optional[float]:
    """The churn `scope` will still show once a group falling off on
    `falloff` has aged off: lines of the scope's groups with a LATER
    fall-off date ÷ `base` activations (0..1; None when base is 0). Groups
    sharing the date fall off together, so they are not 'later'."""
    if not base:
        return None
    later = sum(g["lines"] for g in groups
                if g["cls"] in scope and g["falloff"] > falloff)
    return later / base


def class_tables(lines: List[dict], today: dt.date, box: Optional[dict] = None
                 ) -> List[dict]:
    """The three rolloff tables (TABLE_CLASSES): per table {'cls', 'title',
    'act', 'disc', 'pct' (0-100, None without activations), 'rows'} --
    rows = 14 values in sheet.LIST_HEADERS order: Days Left | Fall-Off Date
    | Lines | All Orders % After Rolloff | <table> % After Rolloff |
    Customer | Sales Rep | Order Date | Activation Date | Disconnect Date |
    Line · IF/OOF | Lines on Acct | Phone / BYOD | Product Type. The two
    percentages are fractions (None when the base is 0): the All Orders %
    divides by the box's All Orders activations, the own % by the table's
    box row (Carlos 2026-11-10 pm: "show the All orders and the all
    wireless % numbers after those lines roll off" -- the wireless table
    keeps exactly those two; BYODs / Air show their own instead)."""
    box = box or product_box(lines, today)
    groups = rolloff_groups(lines, today)
    out = []
    for cls in TABLE_CLASSES:
        rows = []
        for g in groups:
            if g["cls"] != cls:
                continue
            rows.append([
                f"{g['days_left']}d",                         # +0 Days Left
                fmt_date(g["falloff"]),                       # +1 Fall-Off Date
                g["lines"],                                   # +2 Lines
                pct_after(groups, ALL_ORDERS_SCOPE, g["falloff"],
                          box["all_orders"]["act"]),          # +3 All Orders % after
                pct_after(groups, (cls,), g["falloff"], box[cls]["act"]),  # +4 own % after
                g["customer"],                                # +5 Customer
                g["rep"],                                     # +6 Sales Rep
                fmt_date(g["order_date"]),                    # +7 Order Date (Sold)
                fmt_date(g["posted"]),                        # +8 Activation Date
                fmt_date(g["disc_date"]),                     # +9 Disconnect Date
                g["kind"],                                    # +10 Line · IF/OOF
                g["acct_lines"],                              # +11 Lines on Acct
                g["device"],                                  # +12 Phone / BYOD
                g["product"],                                 # +13 Product Type
            ])
        act, disc = box[cls]["act"], box[cls]["disc"]
        out.append({"cls": cls, "title": TABLE_TITLES[cls], "act": act, "disc": disc,
                    "pct": (100.0 * disc / act) if act else None, "rows": rows})
    return out


def activation_rates(lines: List[dict], today: dt.date) -> Tuple[dict, dict]:
    """-> (office, reps) in fill.update_activation_rates' shape:
    {'0-30': {'activated', 'sold', 'rate'}, '31-60': {...}}."""
    def _blank():
        return {b: {"activated": 0, "sold": 0, "rate": None} for b in BUCKETS}
    office = _blank()
    reps: Dict[str, dict] = {}
    for ln in lines:
        od = ln["order_date"]
        if not od or not counts_as_order(ln):   # tablets / wearables / upgrades out
            continue
        age = (today - od).days
        bucket = "0-30" if 0 <= age <= 30 else "31-60" if 31 <= age <= 60 else None
        if bucket is None:
            continue
        act = ln["status"].lower() in ACTIVATED
        for slot in (office[bucket],
                     reps.setdefault(ln["rep"] or "(no rep)", _blank())[bucket]):
            slot["sold"] += 1
            if act:
                slot["activated"] += 1
    for d in [office] + list(reps.values()):
        for b in BUCKETS:
            s = d[b]
            s["rate"] = (s["activated"] / s["sold"]) if s["sold"] else None
    return office, reps


CANCELED = ("canceled", "cancelled", "cancel")


def pending_orders(lines: List[dict], today: dt.date) -> dict:
    """Pending orders (Carlos 2026-11-10: "under the internet section lets
    add pending orders"): lines SOLD in the 0-30 window -- sale-date age,
    the same bucket the activation rate uses -- that are neither activated
    (Posted / Disconnected) nor canceled: Confirmed, Shipped, blank ... still
    waiting to activate. Tablets, wearables and upgrades are not orders here
    (counts_as_order; reported as 'excluded'). Per product (PRODUCT_ORDER; a label the map ignores
    lands in 'Other'), plus the status mix so an unknown terminal status
    shows in the log instead of hiding inside the count. Ties out with the
    activation board: sold = activated + pending + canceled."""
    out: Dict[str, int] = {p: 0 for p in PRODUCT_ORDER}
    out["Other"] = 0
    statuses: Dict[str, int] = collections.Counter()
    canceled = excluded = 0
    for ln in lines:
        od = ln["order_date"]
        if not od or not (0 <= (today - od).days <= WINDOW_DAYS):
            continue
        if not counts_as_order(ln):          # tablets / wearables / upgrades
            excluded += 1
            continue
        st = ln["status"].lower()
        if st in ACTIVATED:
            continue
        if st in CANCELED:
            canceled += 1
            continue
        out[ln["prod"] or "Other"] += 1
        statuses[ln["status"] or "(blank)"] += 1
    res: dict = dict(out)
    res["total"] = sum(out.values())
    res["canceled"] = canceled
    res["excluded"] = excluded
    res["statuses"] = dict(statuses)
    return res


def box_class(ln: dict) -> Optional[str]:
    """'wireless' (a non-BYOD phone line), 'byod' (a BYOD phone line),
    'air', 'internet'; None for a line that is not an order (tablet /
    wearable / upgrade -- counts_as_order) or carries no product."""
    p = ln.get("prod")
    if not p or not counts_as_order(ln):
        return None
    if p == "Wireless":
        return "byod" if ln.get("byod") else "wireless"
    return p.lower()


BOX_CLASSES = ("wireless", "byod", "air", "internet")
# The box row each class belongs to ("All Orders" = wireless + byod + air);
# the tables' own churn-after column is headed "<box row> % After Rolloff".
BOX_LABELS = {"wireless": "Non-BYOD", "byod": "BYODs", "air": "Air",
              "internet": "Internet"}


def product_box(lines: List[dict], today: dt.date) -> dict:
    """The NDS CHURN tab's top-left box (Carlos 2026-11-10: "my churn is
    being looked at also without BYODs"): per class -> {'act', 'disc',
    'pend'}. act / disc = distinct lines activated (Posted or Disconnected)
    whose posted date sits in the 0-30 window -- phones of any TN type,
    plus Air and Internet; pend = sold in the window, not activated, not
    canceled. 'all_orders' = wireless + byod + air: everything but
    Internet, tablets, watches and upgrades."""
    cutoff = today - dt.timedelta(days=WINDOW_DAYS)
    out = {k: {"act": 0, "disc": 0, "pend": 0} for k in BOX_CLASSES}
    seen_act, seen_pend = set(), set()
    for ln in lines:
        cls = box_class(ln)
        if cls is None:
            continue
        key = (cls, _line_key(ln))
        st = ln["status"].lower()
        if st in ACTIVATED:
            posted = ln["posted"]
            if posted and cutoff <= posted <= today and key not in seen_act:
                seen_act.add(key)
                out[cls]["act"] += 1
                if st in DISCONNECTED:
                    out[cls]["disc"] += 1
            continue
        if st in CANCELED:
            continue
        od = ln["order_date"]
        if od and 0 <= (today - od).days <= WINDOW_DAYS and key not in seen_pend:
            seen_pend.add(key)
            out[cls]["pend"] += 1
    out["all_orders"] = {k: out["wireless"][k] + out["byod"][k] + out["air"][k]
                         for k in ("act", "disc", "pend")}
    return out


# Carlos 2026-11-21, holding the Churn by Rep picture: "this isnt matching up
# with what i see on the churn report". That picture bucketed every wireless
# line by SALE date; this tab counts by POSTED date on box_class lines. So the
# per-rep split now comes from here, on product_box's own rules: summed over
# the reps, the 0-30 bucket IS the box's Non-BYOD / BYODs / Air rows.
REP_BUCKETS = (("0-30 Day", 0, WINDOW_DAYS), ("31-60 Day", WINDOW_DAYS + 1, 2 * WINDOW_DAYS))
TOTAL = "__TOTAL__"


def rep_churn(lines: List[dict], today: dt.date, buckets=REP_BUCKETS
              ) -> Dict[Tuple[str, str], Dict[str, Dict[str, int]]]:
    """(box class, rep) -> {bucket: {'act', 'disc'}}, plus (box class,
    TOTAL). Distinct activated lines (Posted / Disconnected) by POSTED-date
    age, box_class lines only (phones of any TN type, Air, Internet; no
    upgrades, tablets or wearables), one count per line key per bucket --
    product_box's rules, so the 0-30 totals equal its act / disc."""
    out: Dict[Tuple[str, str], Dict[str, Dict[str, int]]] = {}
    seen = set()
    for ln in lines:
        cls = box_class(ln)
        st = (ln.get("status") or "").lower()
        posted = ln.get("posted")
        if cls is None or st not in ACTIVATED or not posted or posted > today:
            continue
        age = (today - posted).days
        label = next((b for b, lo, hi in buckets if lo <= age <= hi), None)
        if label is None or (label, cls, _line_key(ln)) in seen:
            continue
        seen.add((label, cls, _line_key(ln)))
        for key in ((cls, ln.get("rep") or "(no rep)"), (cls, TOTAL)):
            c = out.setdefault(key, {b: {"act": 0, "disc": 0} for b, _lo, _hi in buckets})[label]
            c["act"] += 1
            if st in DISCONNECTED:
                c["disc"] += 1
    return out


def box_activation_rates(lines: List[dict], today: dt.date) -> dict:
    """The activation rate per box row, activation_rates' shape per class:
    {'all_orders' | 'wireless' | 'byod' | 'air' | 'internet':
     {'0-30': {'activated', 'sold', 'rate'}, '31-60': {...}}}.
    Sold = distinct lines ordered in the bucket (by sale date; the same
    counts_as_order rule as the office rate), activated = those Posted or
    Disconnected since; all_orders = wireless + byod + air (no Internet,
    like the box's first row). A bucket with no sales rates None."""
    def _blank():
        return {b: {"activated": 0, "sold": 0, "rate": None} for b in BUCKETS}
    out = {k: _blank() for k in BOX_CLASSES}
    seen = set()
    for ln in lines:
        cls = box_class(ln)
        od = ln["order_date"]
        if cls is None or not od:
            continue
        age = (today - od).days
        bucket = "0-30" if 0 <= age <= 30 else "31-60" if 31 <= age <= 60 else None
        if bucket is None:
            continue
        key = (cls, _line_key(ln))
        if key in seen:
            continue
        seen.add(key)
        out[cls][bucket]["sold"] += 1
        if ln["status"].lower() in ACTIVATED:
            out[cls][bucket]["activated"] += 1
    out["all_orders"] = _blank()
    for b in BUCKETS:
        for k in ("wireless", "byod", "air"):
            for f in ("sold", "activated"):
                out["all_orders"][b][f] += out[k][b][f]
    for d in out.values():
        for b in BUCKETS:
            s = d[b]
            s["rate"] = (s["activated"] / s["sold"]) if s["sold"] else None
    return out


# ------------------------------------------------------------- tiers ----

def _pct(disc: int, base: int) -> Optional[float]:
    return (100.0 * disc / base) if base else None


def tier_status(summary: dict, today: dt.date) -> dict:
    """Where the live 0-30 wireless churn sits on the SOW tier charts, next
    to the tier the latest Churn Notice placed us at. The notice is the word
    that pays; the live band is the early read."""
    sp = summary["split"]
    out = {"notice": dict(comp.NOTICE), "products": {},
           "excluded": summary.get("excluded") or {}}
    for key, byod, bands in (("non_byod", False, comp.NONBYOD_0_30),
                             ("byod", True, comp.BYOD_0_30)):
        base, disc = sp[key]["base"], sp[key]["disc"]
        pct = _pct(disc, base)
        tier = comp.tier_for(pct, bands)
        code = comp.NOTICE[key]
        oof, infp = comp.payout(code, byod)
        t90 = comp.notice_90(byod)
        live_code = f"{tier}-{t90}" if tier else None
        live_pay = comp.payout(live_code, byod) if live_code else None
        out["products"][key] = {
            "base": base, "disc": disc, "pct": pct, "tier": tier,
            "notice_code": code, "notice_pay": (oof, infp),
            "live_code": live_code, "live_pay": live_pay,
            "auto": base <= comp.AUTO_TIER_MAX_ACTIVATIONS,
        }
    return out


def status_line(ts: dict) -> str:
    n, b = ts["products"]["non_byod"], ts["products"]["byod"]

    def _live(p, label):
        if p["pct"] is None:
            return f"{label} 0 activated"
        return (f"{label} {p['disc']}/{p['base']} = {p['pct']:.1f}% "
                f"(Tier {p['tier']} band)")
    eff = dt.date.fromisoformat(ts["notice"]["effective"])
    exc = ts.get("excluded") or {}
    names = {"new": "tablet/wearable line", "device": "ported tablet/wearable",
             "upgrade": "upgrade", "untyped": "untyped line"}
    exc_txt = ", ".join(f"{v} {names.get(k, k)}{'s' if v != 1 else ''}"
                        for k, v in sorted(exc.items())) or "none"
    return (f"Churn Notice eff {eff.month}/{eff.day}: Non-BYOD Tier "
            f"{n['notice_code']} (${n['notice_pay'][0]} OOF / ${n['notice_pay'][1]} INFP per port line) · "
            f"BYOD Tier {b['notice_code']} (${b['notice_pay'][0]} / ${b['notice_pay'][1]}).  "
            f"Live 0-30 day: {_live(n, 'Non-BYOD')} · {_live(b, 'BYOD')}.  "
            f"Port lines only, like Smart Circle's churn view (not counted: {exc_txt}).  "
            f"≤{comp.AUTO_TIER_MAX_ACTIVATIONS} port activations in the month = automatic Tier "
            f"{comp.AUTO_TIER}.  Rep tier bonus DNQ: 0-30 churn >{comp.DNQ_CHURN_PCT:.0f}% "
            f"(at {comp.DNQ_CHURN_MIN_ACTIVATIONS}+ activations) or activation rate "
            f"<{comp.DNQ_ACT_RATE_PCT:.0f}% (at {comp.DNQ_ACT_RATE_MIN_SALES}+ sales).")


def probe_text(header: List[str], ix: Dict[str, Optional[int]],
               lines: List[dict], today: dt.date) -> str:
    """What the export carries -- run on Lucy 2 before trusting the mapping."""
    out = [f"header ({len(header)}): " + " | ".join(header)]
    out.append("mapping: " + ", ".join(
        f"{k}={header[i]!r}" if i is not None else f"{k}=MISSING"
        for k, i in ix.items()))
    out.append(f"lines on owner: {len(lines)}")
    for key in ("status", "product", "reason", "tn_type", "if_oof", "wireless_type"):
        c = collections.Counter(ln[key] or "(blank)" for ln in lines)
        out.append(f"{key}: " + ", ".join(f"{k}={v}" for k, v in c.most_common(12)))
    out.append(f"byod lines: {sum(1 for ln in lines if ln['byod'])}; "
               f"with BAN: {sum(1 for ln in lines if ln['ban'])}; "
               f"with SPE: {sum(1 for ln in lines if ln['spe'])}; "
               f"with posted: {sum(1 for ln in lines if ln['posted'])}; "
               f"with status date: {sum(1 for ln in lines if ln['status_date_d'])}")
    ods = [ln["order_date"] for ln in lines if ln["order_date"]]
    pds = [ln["posted"] for ln in lines if ln["posted"]]
    if ods:
        out.append(f"order dates {min(ods)} .. {max(ods)}")
    if pds:
        out.append(f"posted dates {min(pds)} .. {max(pds)}")
    s = churn_summary(lines, today)
    out.append(f"0-30 by posted: base {s['base']} disc {s['disc']} split {s['split']}")
    um = unmapped_products(lines, today)
    if um:
        out.append(f"UNMAPPED products in window: {um}")
    reasonish = [h for h in header if any(k in h.lower() for k in
                                           ("reason", "pmt", "cancel", "churn", "rolloff"))]
    out.append("reason-ish headers: " + (" | ".join(reasonish) or "(none)"))
    out.append(f"non-pay days populated: {sum(1 for ln in lines if ln['nonpay_days'])}")
    units = churn_units(lines, today)
    wl = [u for u in units if u["prod"] == "Wireless"]
    out.append("0-30 wireless units by tn_type: " + ", ".join(
        f"{k}={v}" for k, v in collections.Counter(u["tn_type"] or "(blank)" for u in wl).most_common()))
    kinds = collections.Counter(
        "tablet/watch" if any(w in (u["device"] + " " + u["package"]).lower()
                              for w in ("tab ", "tab-", "tablet", "watch", "ipad", "wearable"))
        else ("byod" if u["byod"] else "phone") for u in wl)
    out.append("0-30 wireless units by device kind: " + ", ".join(f"{k}={v}" for k, v in kinds.items()))
    out.append("0-30 wireless lines by line_kind (all, before the port filter): " + ", ".join(
        f"{k}={v}" for k, v in collections.Counter(
            line_kind(u) for u in churn_units(lines, today, ports_only=False)
            if u["prod"] == "Wireless").most_common()))
    out.append("0-30 UNITS (customer | rep | posted | status | tn_type | device | package | byod | if_oof | reason | nonpay | spe):")
    for u in sorted(units, key=lambda x: (x["rep"], x["posted"] or dt.date.min)):
        out.append(" | ".join(str(x) for x in (
            u["customer"], u["rep"], u["posted"], u["status"], u["tn_type"], u["device"][:40],
            u["package"][:40], "BYOD" if u["byod"] else "", u["if_oof"], u["reason"],
            u["nonpay_days"], u["spe"])))
    return "\n".join(out)
