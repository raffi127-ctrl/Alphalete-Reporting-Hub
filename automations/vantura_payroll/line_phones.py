"""The line's phone number in RAW 'Description Detail' (Carlos 2026-12-22:
"on the payroll under the description detail can we add the phone number of
the line").

How a deposit line finds its phone: the DD export's `cl.Production Lookup`
(SPE-xxxxxxxx) is the same id as the NDS ORDER LOG's `spe.Name`, and that
row's `spe.TN` is the line's number. Only NDS lines join (fiber / B2B / BOX
come from other workbooks); a line with no match keeps its detail as is.

Description Detail is display-only: Payroll.gs copies RAW col F to the
Commission blocks and nothing computes from it (REMOVELINE keys on the line
index, the P&L on B/E/H/I/J). So adding the phone never moves money.
"""
from __future__ import annotations

import re
from collections import defaultdict

SEP = " · "


def spe_key(v) -> str:
    """'SPE-09660065' / '9660065' -> '9660065' (same rule as fiber dd_rates)."""
    return str(v or "").strip().upper().replace("SPE-", "").lstrip("0")


def fmt_phone(v) -> str:
    """Any spelling of a 10-digit US number -> '945-399-3099'; '' if not one."""
    d = re.sub(r"\D", "", str(v or ""))
    if len(d) == 11 and d.startswith("1"):
        d = d[1:]
    return f"{d[:3]}-{d[3:6]}-{d[6:]}" if len(d) == 10 else ""


def with_phone(detail, phone: str) -> str:
    """Detail cell with the phone added once: '' -> phone, '4 Threshold' ->
    '4 Threshold · phone'; a cell that already has the number is unchanged."""
    cur = str(detail or "").strip()
    if not phone or phone in cur:
        return cur
    return f"{cur}{SEP}{phone}" if cur else phone


def phone_map(header, rows) -> dict:
    """NDS ORDER LOG rows -> {spe_key: phone}. Columns found by name."""
    from automations.office_metrics.nds_orderlog import _find, _cell
    i_spe = _find(header, "spe.name")
    norm = [str(h).strip().lower() for h in header]
    i_tn = norm.index("spe.tn") if "spe.tn" in norm else None   # never 'spe.tn type'
    if i_spe is None or i_tn is None:
        raise ValueError("order log has no spe.Name / spe.TN column: "
                         + " | ".join(header[:40]))
    out = {}
    for r in rows:
        k, ph = spe_key(_cell(r, i_spe)), fmt_phone(_cell(r, i_tn))
        if k and ph:
            out.setdefault(k, ph)
    return out


def pull_phone_map(days: int = 90, log=print) -> dict:
    """Pull (or reuse today's cached) NDS ORDER LOG, every owner, `days` back."""
    from automations.office_metrics import nds_orderlog as NO
    path = NO.pull(days=days)
    rows = NO._read_csv(path)
    if not rows:
        raise ValueError(f"empty order log export {path}")
    m = phone_map(rows[0], rows[1:])
    log(f"line phones: order log {len(rows) - 1:,} row(s), {len(m):,} line number(s) ({days}d)")
    return m


def phones_for(data, i_pl, pmap) -> list:
    """Per DD data row: the line's phone ('' when no Production Lookup match)."""
    out = []
    for r in data:
        v = r[i_pl] if i_pl is not None and i_pl < len(r) else ""
        out.append(pmap.get(spe_key(v), ""))
    return out


def match_rows(dd_keys, dd_phones, raw_keys) -> list:
    """Assign phones to RAW rows by content key, first-in-first-out inside a
    key group, so a file loaded in order maps back row for row. Rep is left
    out of the key on purpose: Payroll Transfers rewrite RAW col B."""
    pool = defaultdict(list)
    for k, ph in zip(dd_keys, dd_phones):
        pool[k].append(ph)
    out = []
    for k in raw_keys:
        out.append(pool[k].pop(0) if pool.get(k) else None)
    return out
