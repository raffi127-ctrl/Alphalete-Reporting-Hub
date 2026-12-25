"""Cells made of several amounts are written as a visible SUM, not a flat number.

Eve 2026-12-25: she checks the bot's tab week by week and wants to click a cell
and see each amount in it, the way she types it on her own tab:

    Special Override (Raf)  = payout + profit share          =27865 + 24246.02
    ALL ORG row             = regular + captain/special + credico

`Sum` is a float (the total), so every comparison and print works unchanged; it
only turns into a formula at the write, through `cell()`.

THE SPACES AROUND THE SIGN ARE THE BOT'S SIGNATURE. The backtrack never
overwrites a formula a person typed (`=7650.62+4.14`, no spaces), but it must
still be able to correct its OWN sums, or every week would freeze at its first
fill. `is_bot_sum` tells the two apart. Editing a bot sum by hand (`...+4.14`)
breaks the pattern, so the edited cell is protected from then on.
"""
from __future__ import annotations

import re

_NUM = r"\d+(?:\.\d+)?"
_BOT = re.compile(rf"^=-?{_NUM}(?: [+-] {_NUM})+$")
_ANY = re.compile(rf"^=\s*[+-]?\s*{_NUM}(?:\s*[+-]\s*{_NUM})*$")


class Sum(float):
    """The total, remembering the amounts it is made of (zeros dropped)."""
    def __new__(cls, parts):
        flat = []
        for p in parts:
            flat.extend(p.parts if isinstance(p, Sum) else [p or 0])
        flat = [round(float(p), 2) for p in flat]
        self = super().__new__(cls, round(sum(flat), 2))
        self.parts = [p for p in flat if p]
        return self


def _fmt(v):
    return f"{abs(v):.2f}".rstrip("0").rstrip(".")


def cell(v):
    """What to write: a formula for 2+ amounts, the plain number otherwise."""
    if not isinstance(v, Sum):
        return v
    if len(v.parts) < 2:
        return float(v)
    out = "=" + ("-" if v.parts[0] < 0 else "") + _fmt(v.parts[0])
    for p in v.parts[1:]:
        out += (" - " if p < 0 else " + ") + _fmt(p)
    return out


def is_bot_sum(raw):
    return isinstance(raw, str) and bool(_BOT.match(raw))


def parts_of(raw, value):
    """The amounts inside a cell: a numbers-only formula is split, anything else
    (plain number, cell references, blank) is its single `value`."""
    if isinstance(raw, str) and _ANY.match(raw):
        return [float(re.sub(r"\s+", "", t))
                for t in re.findall(rf"[+-]?\s*{_NUM}", raw[1:])]
    return [value] if value else []


def replace_part(parts, old, new):
    """`parts` with the amount `old` changed to `new`. When `old` is not one of
    them it is taken out of the first amount, so the total is always right."""
    old, new = round(old or 0, 2), round(new or 0, 2)
    parts = [round(p, 2) for p in parts]
    if old == 0:
        return parts + [new]
    if old in parts:
        # last match: captain/special always comes after the regular
        i = len(parts) - 1 - parts[::-1].index(old)
        return parts[:i] + [new] + parts[i + 1:]
    first = parts[0] if parts else 0
    return [round(first - old, 2), new] + parts[1:]
