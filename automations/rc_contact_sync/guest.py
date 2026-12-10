"""Customers for the contacts-and-wrap-up-text pipeline.

SINCE 2026-10-27 (Carlos: "instead of rafs sara plus can you start using my
nds sara plus"): sourced from the NDS merged SaraPlus pull (alphaletegp +
b2batt dealers, nds_metrics' cache), crew-filtered, from 2026-10-20 on. The
Raf-era notes below are history: the envelope path is retired.

Carlos 2026-10-08: "My guys started selling under Rafael's code last Tuesday
[2026-09-29], so go ahead and check everything as of last Tuesday. Let us
know who's received the text message and who hasn't, and add all those
customers into the contact list." His reps sell ONLY under Raf's code until
they move onto his own AT&T NDS code (~mid-Oct), so the daily scrape of
Carlos's dealer sees none of these orders.

NO SECOND SARAPLUS LOGIN. The Lucy 1 raf_guest_orders pull (see
sp_order_log/raf_guest.py) already lands the guest roster's full Sales Order
History rows on the control sheet, and that export carries everything the
RUNBOOK's step 2 needs -- rep (`User Name`), business (`Business Name`),
customer (`Customer Name`), phone and `Order Date`. This module only decodes
that envelope and shapes the rows like sara.scrape() does; contacts, the
texted() check and the Slack post are the pipeline's own, unchanged.

Headers are matched TOLERANTLY (("Phone", "spe.Phone"), spacing ignored)
because the CSV export and the on-screen grid have disagreed before --
sp_order_log reads `spe.Phone` where the grid says `Phone`. A row with no
phone still goes through: run() already logs-and-skips it, which is the
visibility we want, not a silent drop here.
"""
from __future__ import annotations

import csv
import datetime as dt
import re
import io
from typing import Dict, List, Optional, Tuple, Sequence

# (what we call it, the headers it may hide under -- checked in order,
# spacing/case ignored)
_COLS = {
    "order_id": ("Order ID",),
    "order_date": ("Order Date",),
    "rep": ("User Name",),
    "business": ("Business Name", "Company Name"),
    "customer_name": ("Customer Name",),
    "phone": ("Phone", "spe.Phone", "Primary Phone", "Phone Number"),
}


def _key(h: str) -> str:
    return str(h or "").replace(" ", "").replace(".", "").strip().lower()


def _header_map(fieldnames: List[str], log=print) -> Dict[str, str]:
    by_key = {_key(f): f for f in fieldnames or []}
    out: Dict[str, str] = {}
    for ours, cands in _COLS.items():
        for c in cands:
            if _key(c) in by_key:
                out[ours] = by_key[_key(c)]
                break
    # business is OPTIONAL: Raf's fiber export is residential and carries no
    # business column at all (seen live 2026-10-08) — the contact just gets
    # no Company, and run.py's label falls back to the customer's name.
    missing = [k for k in _COLS if k not in out and k not in ("phone",
                                                             "business")]
    if missing:
        # chunked, so the full header survives the queue's result-cell cap
        fl = [str(f) for f in (fieldnames or [])]
        for i in range(0, len(fl), 6):
            # print, not log: wrapup silences the loader's log and this
            # dump must reach the run log regardless
            print("GHDR%d: %s" % (i // 6, " | ".join(fl[i:i + 6])),
                  flush=True)
        raise RuntimeError(
            "NDS SOH export is missing column(s) %s — GHDR lines above "
            "carry the full header" % (missing,))
    if "phone" not in out:
        log("guest rows: NO phone column found (tried %s) — every guest "
            "customer will be skipped as phoneless; fix guest._COLS"
            % (_COLS["phone"],))
    return out


def _parse_us_date(v: str) -> Optional[dt.date]:
    s = str(v or "").strip().split()[0] if str(v or "").strip() else ""
    try:
        m, d, y = s.split("/")
        return dt.date(int(y), int(m), int(d))
    except (ValueError, AttributeError):
        try:
            return dt.date.fromisoformat(s)
        except ValueError:
            return None


def _norm(v: str) -> str:
    return " ".join(str(v or "").split())


def guest_customers(since: dt.date, until: dt.date,
                    log=print) -> List[Dict[str, str]]:
    """The crew's NDS orders with Order Date in [since, until], shaped
    like sara.scrape()'s rows.

    SOURCE (2026-10-29, third switch): the WIRELESS PER-LINE FEED
    (nds_metrics.wireless_pull), because the alphaletegp SOH export has
    no Customer Name column at all and the 6:45 check died on it every
    morning. The feed carries customer first+last, contact phone, DSI,
    Wireless Order # and BAN — which also fills the wrap-up text's
    blanks. The 6:10 daily pull writes the cache this reads; a missing
    cache pulls fresh (browser, ~2 min)."""
    from automations.nds_metrics import run as NM
    from automations.icd_alerts.rep_names import one_day_seller
    from automations.nds_metrics import wireless_pull as WP
    from automations.total_knocks import guests as gst

    today = dt.date.today()
    f = WP.cached(today)
    if f is None:
        log("guest rows: no wireless cache today — pulling fresh")
        data = WP.pull(today - dt.timedelta(days=31), today, log=log)
        f = NM.OUT_DIR / f"nds_wireless_{today.isoformat()}.html"
        f.write_bytes(data)
    orders, feed_lines = WP.parse(f.read_bytes(), log=lambda *a, **k: None)

    _is_crew = crew_matcher()

    since = max(since, NM.NDS_SINCE)
    out: List[Dict[str, str]] = []
    for o in orders:
        d = _parse_us_date(o.get("order_date", ""))
        if d is None or not (since <= d <= until):
            continue
        # Someone else on this login that day (rep_names.SOLD_UNDER): the rep
        # in the customer's thread is the one who sold it (Carlos 2026-12-10).
        rep = one_day_seller("carlos-b2batt", d, o.get("rep", ""))
        if not _is_crew(rep):
            continue
        out.append({
            "order_id": _norm(o.get("dsi", "")),
            "day": d.isoformat(),
            "order_date": _norm(o.get("order_date", "")),
            "rep": _norm(rep),
            "business": "",
            "customer_name": _norm(o.get("customer", "")),
            "phone": _norm(o.get("phone", "")),
            "alt_phones": [],
            "wireless_order": _norm(o.get("wireless_order", "")),
            "ban": _norm(o.get("ban", "")),
            "lines": order_lines(o, feed_lines),
        })
    log("crew rows (NDS wireless feed): %d order(s) %s..%s"
        % (len(out), since, until))
    for c in out:
        log("  %-10s %-14s %-24s %s"
            % (c["day"], c["order_id"], c["customer_name"][:24],
               c["phone"] or "NO PHONE"))
    return out


# Reps on Carlos's NDS Order Log (Owner = Carlos Hidalgo) that the shared
# total_knocks roster (frozen 2026-09-25, Raf-campaign era) does not carry.
# Found 2026-11-02: their customers were silently outside the contact sync
# and the never-texted check ("no contact phone" on the delivered text).
# The roster module serves other boards, so the widening lives HERE.
NDS_EXTRA_CREW = [
    "Cinthya Reyes",
    "Yahir Uriel Lopez",
    "Annett Climaco",
    "Brianna Belen Contreras",
    "Esmeralda Gonzalez",
    "Nathaly Elizabeth Molina Benitez",
    "Jorge Jose Hernandez Molina",
]


def order_log_reps(log=print) -> List[str]:
    """Every rep on the NDS Order Log tab. 2026-11-21: seven reps (28
    customers) were on the tab but never on the hand-kept list, so their
    customers got no contact and no wrap-up -- a customer's reply came in as
    a bare number and nobody saw it. The tab is the roster Carlos reads;
    [] when it cannot be read (the static list then stands alone)."""
    try:
        from automations.nds_metrics import order_log_tab as T
        from automations.recruiting_report.fill import _retry, open_by_key
        rows = _retry(lambda: open_by_key(T.VANTURA_SHEET_ID).worksheet(T.TAB).get_all_values())
        i = [_norm(h).lower() for h in rows[0]].index("rep")
        return sorted({_norm(r[i]) for r in rows[1:] if i < len(r) and _norm(r[i])})
    except Exception as e:  # noqa: BLE001 -- a tab read never sinks the sync
        log("  (NDS Order Log reps unreadable: %s: %s -- static crew list only)"
            % (type(e).__name__, str(e)[:120]))
        return []


_TAB_REPS: Optional[List[str]] = None


def crew_names() -> List[str]:
    global _TAB_REPS
    from automations.total_knocks import guests as gst
    if _TAB_REPS is None:
        _TAB_REPS = order_log_reps()
    return (gst.roster("Rafael Hidalgo", "Carlos Hidalgo")
            + ["Carlos Hidalgo"] + list(NDS_EXTRA_CREW) + list(_TAB_REPS))


def crew_matcher():
    """name -> bool, the roster's own token-subsequence match ("Nicholas
    Smedra" claims "Nicholas Paul Smedra", and the other way round)."""
    from automations.total_knocks import guests as gst
    toks = [gst._tokens(n) for n in crew_names()]

    def _is_crew(n: str) -> bool:
        t = gst._tokens(n)
        return any(gst._subseq(ct, t) or gst._subseq(t, ct) for ct in toks)
    return _is_crew


_PHONE_RE = re.compile(r"^\D*(\d{3})\D*(\d{3})\D*(\d{4})\D*$")


def line_phone(line: Dict[str, str]) -> str:
    """The LINE's own phone number off a wireless_pull line dict. The feed
    parser has two columns swapped on Port lines (README 10/29: the number
    shows under 'device'), so take the first phone-shaped value among the
    candidates rather than trusting one field name. '' when none."""
    for k in ("device", "line_number", "line_phone"):
        v = str(line.get(k) or "").strip()
        if _PHONE_RE.match(v):
            return v
    return ""


def order_lines(order: Dict[str, str], feed_lines: Sequence[Dict[str, str]]
                ) -> List[Dict[str, str]]:
    """The order's lines as [{line, phone, type, status}], matched on
    Wireless Order # then DSI #, in line-number order."""
    wo = _norm(order.get("wireless_order", ""))
    dsi = _norm(order.get("dsi", ""))
    out = []
    for l in feed_lines:
        same = (wo and _norm(l.get("wireless_order", "")) == wo) or \
               (not wo and dsi and _norm(l.get("dsi", "")) == dsi)
        if not same:
            continue
        n = _norm(l.get("line_no", ""))
        if not n:
            continue           # a header-shaped row the parser called a line
        out.append({"line": n, "phone": line_phone(l),
                    "type": _norm(l.get("line_type", "")),
                    "status": _norm(l.get("line_status", ""))})
    out.sort(key=lambda x: (int(x["line"]) if x["line"].isdigit() else 999, x["line"]))
    return out


def extra_line_contacts(cust: Dict) -> List[Dict[str, str]]:
    """Carlos 2026-11-02: "add in the other lines on the account ... label
    them as the second line and third line on the account, just in case
    those customers reach out or we reach out to that phone number."

    The lines whose number is NOT the order's main contact number, one
    entry per distinct number: [{line, phone, label}] with label like
    "Line 2". The main contact number is the customer's own contact and
    already has its contact; a line that shares it gets nothing extra."""
    from automations.rc_contact_sync.ringcentral import norm_phone
    main = norm_phone(cust.get("phone", ""))
    seen = {main} if main else set()
    out = []
    for l in cust.get("lines") or []:
        ph = norm_phone(l.get("phone", ""))
        if not ph or ph in seen:
            continue
        seen.add(ph)
        out.append({"line": l["line"], "phone": l["phone"],
                    "label": "Line %s" % l["line"]})
    return out


def first_day(day: dt.date) -> dt.date:
    """The first sale day a run FOR `day` covers. There is no Sunday run, so
    Monday's (day = Sunday) also takes Saturday: until 2026-11-25 every
    Saturday's customers fell between the two and got no contact (Carlos
    asked after 11/21's six were missing)."""
    return day - dt.timedelta(days=1) if day.weekday() == 6 else day


def for_day(day: dt.date, log=print) -> Tuple[List[Dict[str, str]], Optional[str]]:
    """The daily run's fail-open wrapper: ([customers], error or None)."""
    try:
        return guest_customers(first_day(day), day, log=log), None
    except Exception as e:  # noqa: BLE001
        msg = "%s: %s" % (type(e).__name__, str(e)[:200])
        log("guest rows: FAILED (%s) — today's run covers Carlos's own "
            "dealer only" % msg)
        return [], msg
