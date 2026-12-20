"""The values for an AT&T Residential escalation, off the NDS Order Log.

Carlos 2026-12-20 (Loom "Submitting an Escalation in Owner Bill"): log in to
OwnerVille as Carlos -> Webforms -> "ATT Residential Escalation Submission
Form" -> Access; fill it from the customer's row on the order log, describe
the issue with NO rep names, email notifications Yes, Submit.

The form (services.tfaforms.net/4962010) carries an "I'm not a robot" check,
so a PERSON ticks it and presses Submit. This module only gathers what goes
in each box, so filling the form takes seconds:

    python -m automations.rc_contact_sync.escalation "Pat Example" --reason "Trade-In Issue" \
        --text "Customer is trying to turn in their phones ..."
    python -m automations.rc_contact_sync.escalation 214-555-0101

Read-only: one read of the 'NDS Order Log' tab. The steps live in
workflows/att-escalation.md. Python 3.9-safe.
"""
from __future__ import annotations

import argparse
import re
from typing import Dict, List, Optional, Sequence

TYPES = ("ATT Wireless Customer Escalation", "ATT Internet Customer Escalation",
         "ATT TV Customer Escalation")
# The form's Escalation Reason list for wireless (read off the form 2026-12-20).
WIRELESS_REASONS = (
    "ABP Issue", "Account Changes", "Activation Assistance", "Activation Issues", "Adding SOC",
    "Assistance Unlocking Device", "Bill payment", "Buyer's Remorse",
    "Cancelled account being billed", "Customer Locked Out of Device", "Disputing Bill",
    "Exchange Assistance", "Fan Code Issue", "Fee Needs To Be Waived", "General Question",
    "Gift Card Issue", "IHX Potential Issue", "Insurance Issue", "Lost / Stolen in transit",
    "Migration or Prepaid to Postpaid", "Misquote ABP", "Misquote FAN", "Misquote Fee",
    "Misquote First Bill", "Misquote Gift Card", "Misquote Insurance",
    "Misquote International Plan", "Misquote Monthly Raecurring Charges",
    "Misquote New Line Credit", "Misquote Next Up", "Misquote Port Credit",
    "Misquote Previous Provider Payoff", "Misquote Tiered Offer", "Misquote Trade-In",
    "Misquote Upgrade", "Missing Credits", "Missing Gift Card", "Missing tax refund",
    "Next Up Issue", "Order Support", "Porting Issue", "Premium to Starter", "Process Trade-In",
    "Technical Support", "Temporary Number Assigned", "Trade-In Issue", "Upgrade Issue")
ORIGINS = ("Customer", "ICD", "Corporate Client")


def _digits(v) -> str:
    d = re.sub(r"\D", "", str(v or ""))
    return d[-10:] if len(d) >= 10 else d


def _phone(v) -> str:
    d = _digits(v)
    return "%s-%s-%s" % (d[:3], d[3:6], d[6:]) if len(d) == 10 else str(v or "").strip()


def pick_reason(text: str) -> Optional[str]:
    """The form's own spelling of a reason, case-insensitive; None if not on the list."""
    want = " ".join(str(text or "").lower().split())
    return next((r for r in WIRELESS_REASONS if r.lower() == want), None)


def find_order(header: Sequence[str], rows: Sequence[Sequence[str]], who: str) -> List[Dict[str, str]]:
    """Every line of the newest order matching a name (all words) or a phone number."""
    h = [str(x).strip().lower() for x in header]
    need = ("customer", "phone #", "dsi #", "ban", "line", "order date")
    missing = [n for n in need if n not in h]
    if missing:
        raise RuntimeError("NDS Order Log has no %s column" % ", ".join(repr(m) for m in missing))
    col = {n: h.index(n) for n in h}

    def g(r, n):
        i = col.get(n)
        return str(r[i]).strip() if i is not None and i < len(r) else ""

    digits = _digits(who)
    words = [w for w in str(who).lower().split() if w]
    if len(digits) == 10:
        hits = [r for r in rows if _digits(g(r, "phone #")) == digits]
    else:
        hits = [r for r in rows if words and all(w in g(r, "customer").lower() for w in words)]
    if not hits:
        return []
    # the order (DSI #) of the newest matching line, all of its lines
    from automations.rc_contact_sync.followup import _parse_date
    newest = max(hits, key=lambda r: (_parse_date(g(r, "order date")) or __import__("datetime").date.min))
    dsi = g(newest, "dsi #")
    lines = [r for r in rows if g(r, "dsi #") == dsi] if dsi else [newest]
    out = []
    for r in sorted(lines, key=lambda r: int(g(r, "line")) if g(r, "line").isdigit() else 99):
        out.append({k: g(r, k) for k in ("customer", "phone #", "email", "dsi #", "ban", "line",
                                         "order date", "rep", "device", "line status", "wireless order #")})
    return out


def form_values(lines: Sequence[Dict[str, str]], *, reason: str, text: str,
                etype: str = TYPES[0], origin: str = "Customer", other: str = "na") -> Dict[str, str]:
    """What goes in each box of the form, in the form's order. The primary
    phone is line 1's number (what Carlos used in the Loom)."""
    first = lines[0]
    return {
        "Escalation Type": etype,
        "Escalation Reason": reason,
        "If Other, please explain": other,
        "Origin (Issue reported by...)": origin,
        "SPM Order Number": first["dsi #"],
        "Account Number": first["ban"],
        "Customer Name": first["customer"],
        "Customer Email": next((l["email"] for l in lines if l["email"]), ""),
        "Primary Phone Number": _phone(first["phone #"]),
        "Detailed Description of the Issue": text,
        "I would like to receive email notifications": "Yes",
    }


def rep_names_in(text: str, lines: Sequence[Dict[str, str]]) -> List[str]:
    """Rep names the description mentions -- the form says never include them."""
    low = (text or "").lower()
    hits = []
    for rep in {l["rep"] for l in lines if l.get("rep")}:
        if any(len(p) > 2 and re.search(r"\b%s\b" % re.escape(p.lower()), low) for p in rep.split()):
            hits.append(rep)
    return sorted(hits)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="escalation", description="Form values for an AT&T escalation")
    ap.add_argument("who", nargs="+", help="customer name or phone number")
    ap.add_argument("--reason", default="", help="Escalation Reason, as the form spells it")
    ap.add_argument("--text", default="", help="Detailed Description of the Issue (no rep names)")
    ap.add_argument("--origin", default="Customer", choices=ORIGINS)
    a = ap.parse_args(argv)
    reason = pick_reason(a.reason) if a.reason else ""
    if a.reason and not reason:
        print("✗ %r is not on the form's list. Pick one of:\n  %s" % (a.reason, "\n  ".join(WIRELESS_REASONS)))
        return 2
    from automations.nds_metrics import order_log_tab as T
    from automations.recruiting_report.fill import _retry, open_by_key
    rows = _retry(lambda: open_by_key(T.VANTURA_SHEET_ID).worksheet(T.TAB).get_all_values())
    lines = find_order(rows[0], rows[1:], " ".join(a.who))
    if not lines:
        print("✗ no order on the NDS Order Log for %r" % " ".join(a.who))
        return 1
    print("order: %s  ·  ordered %s  ·  rep %s  ·  %d line(s)" % (
        lines[0]["wireless order #"], lines[0]["order date"], lines[0]["rep"], len(lines)))
    for l in lines:
        print("  line %s  %s  %s  %s" % (l["line"], _phone(l["phone #"]), l["device"], l["line status"]))
    print()
    for k, v in form_values(lines, reason=reason or "(pick one)", text=a.text or "(write it)",
                            origin=a.origin).items():
        print("%-45s %s" % (k, v))
    reps = rep_names_in(a.text, lines)
    if reps:
        print("\n✗ the description names the rep (%s) -- the form says never include rep names" % ", ".join(reps))
        return 2
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
