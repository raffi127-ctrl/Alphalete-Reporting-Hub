"""The ported numbers that ride along with the account phone on a customer text.

Carlos 2026-12-21: "Whenever the number on the account and numbers being
ported over don't match we need to text the number on the account as well."

Every customer text (wrap-up, shipped, delivered, check-in) goes to the
order's account (contact) phone. On about 1 in 5 port orders that phone is
none of the numbers being ported in (order_log_tab.contact_notes writes
"Account phone ... is NOT one of the ported numbers" into Notes for those),
so the number the customer actually carries never heard from us. For those
orders the text now goes to the account phone AND every ported number.
Orders with no Port line, or whose account phone IS one of the ported
numbers, are unchanged: account phone only.

Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Sequence

from automations.rc_contact_sync.ringcentral import norm_phone


def _is_port(kind: str) -> bool:
    return str(kind or "").strip().lower().startswith("port")


def extra_numbers(account_phone: str, lines: Iterable[Dict[str, str]]) -> List[str]:
    """The ported numbers (10 digits, in line order, no repeats) to add next
    to `account_phone`, or [] when the order ports nothing or the account
    phone is one of the ported numbers. `lines`: [{"type", "phone"}]."""
    acct = norm_phone(account_phone)
    ported: List[str] = []
    for l in lines:
        ph = norm_phone(l.get("phone", ""))
        if _is_port(l.get("type", "")) and len(ph) == 10 and ph not in ported:
            ported.append(ph)
    if len(acct) != 10 or not ported or acct in ported:
        return []
    return ported


def _key(kind: str, v: str) -> str:
    v = " ".join(str(v or "").split()).lower()
    return "%s:%s" % (kind, v) if v else ""


def tab_lines(header: Sequence[str], rows: Sequence[Sequence[str]]) -> Dict[str, List[Dict[str, str]]]:
    """The NDS Order Log tab's lines as {order key: [{"type", "phone"}]},
    keyed both "wo:<Wireless Order #>" and "dsi:<DSI #>" (for_order looks up
    the Wireless Order # first). Columns found by header name."""
    cols = {" ".join(str(h).split()).lower(): i for i, h in enumerate(header)}

    def cell(r, name):
        i = cols.get(name.lower())
        return str(r[i]).strip() if i is not None and i < len(r) else ""

    out: Dict[str, List[Dict[str, str]]] = {}
    for r in rows:
        line = {"type": cell(r, "Type"), "phone": cell(r, "Phone #")}
        for k in (_key("wo", cell(r, "Wireless Order #")), _key("dsi", cell(r, "DSI #"))):
            if k:
                out.setdefault(k, []).append(line)
    return out


def for_order(account_phone: str, wireless_order: str, dsi: str,
              by_order: Dict[str, List[Dict[str, str]]]) -> List[str]:
    """extra_numbers() for one order, its lines looked up in tab_lines()."""
    lines = by_order.get(_key("wo", wireless_order)) or by_order.get(_key("dsi", dsi)) or []
    return extra_numbers(account_phone, lines)


def recipients(account_phone: str, extra: Sequence[str], *others: str) -> List[str]:
    """The group: account phone, the extra ported numbers, then `others`
    (the rep), each once."""
    out: List[str] = []
    seen = set()
    for n in [account_phone, *extra, *others]:
        k = norm_phone(n)
        if k and k not in seen:
            seen.add(k)
            out.append(n)
    return out
