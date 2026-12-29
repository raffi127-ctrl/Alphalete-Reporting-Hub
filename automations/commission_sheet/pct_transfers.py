"""ATT Sales Transfers -> the %-payout workbook (Maud's Loom 2026-11-24).

Reads "ATT Sales Transfers" on All in One Local Office - Raf and applies every
open row whose customer ACTIVATED this week (= is on this week's DD):

  * TRANSFER — "Your Name" gets the sale that sits under "Name that the Sale
    is under". The customer's DD lines are moved to the right rep (Edited,
    their tab, their revenue + commission).
  * CUSTOMER BONUS — "Your Name" reads "$20 bonus"; the rep the sale is under
    earns it, PER ACTIVATED LINE: the rate comes from the Notes ("$20 x 4"),
    else the amount / quantity. Shown as "<Customer> bonus".
  * SPLIT — Notes like "Safiya gets 70%, Leo gets 35%": the sale's revenue is
    paid as a customer bonus to each named rep at their %, and is left out of
    the sale rep's own commission (marked "Split sale").
  * 50% SPLIT WITH A NEW START — the form's "splitting of commission with new
    Start or leader training?" answer says 50% / split with a new start (form
    changed 2026-11-29). The sale's revenue is shared 50/50 (each gets half as
    Revenue Brought In) and the LEADER's % is paid on each half: $300 sale,
    leader at 40% -> leader $60, new start $60 (Maud 2026-11-30). Who is the
    new start: the person named in "Do you want to split this with a new
    Start?" if it's a name, else whichever of the two is a new start / Entry
    Level on the board, else "Your Name". Applied in pct_payout (needs the board).

Status written back to the tab (column L), with column M ("Paid Weeks") keeping
how many lines were paid in which week, so a re-run of the same week is safe:
  PAID                   every line in the Quantity column has activated
  PARTIALLY (k of n)     some lines activated; the rest pay when they do
  CANCELLED              still not activated 45+ days after the sale date
Rows already PAID / CANCELLED / QUIT are left alone. Anything that can't be
matched safely is left blank and listed on the workbook's "Transfers to Check"
tab with the reason.

Lines are counted as distinct SPE numbers (cl.Production Lookup) on the DD's
"Base" rows for that customer — every phone line / internet has its own.
"""
from __future__ import annotations

import collections
import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from automations.commission_sheet import config as C
from automations.commission_sheet.names import customer_keys, match_person, nrm, similar

PAID, CANCELLED = "PAID", "CANCELLED"
DONE = {"PAID", "CANCELLED", "QUIT"}
CANCEL_AFTER_DAYS = 45
WEEKS_HEADER = "Paid Weeks"
SPLIT_NOTE = "Split sale"
#: the new start's half of a 50% split: in their Revenue Brought In, paid at
#: the leader's % (not their own) — the payout tab's Commission skips it.
NS_SPLIT_TAG = "New start 50% split"
LEADER_SPLIT_TAG = "Leader 50% split"


def is_ns_split(answer) -> bool:
    """The form's split question answer -> 50% split with a new start?"""
    t = str(answer or "").lower()
    return "100%" not in t and ("50%" in t or ("split" in t and "new start" in t))


@dataclass
class Plan:
    moves: List[Tuple[int, str, str]] = field(default_factory=list)    # (edited idx, to rep, note)
    split: List[int] = field(default_factory=list)                     # edited idx
    # (edited idxs, "Your Name" rep, rep the sale is under, named new start, check row)
    ns_splits: List[tuple] = field(default_factory=list)
    bonuses: List[Tuple[str, str, float]] = field(default_factory=list)  # (rep, label, $)
    # "70% gross revenue bonus": (edited idxs, %, rep the sale is under / earner)
    rate_lines: List[Tuple[List[int], float, str]] = field(default_factory=list)
    updates: Dict[int, Tuple[str, str]] = field(default_factory=dict)  # row -> (status, weeks)
    checks: List[list] = field(default_factory=list)                   # rows for the check tab
    applied: List[str] = field(default_factory=list)                   # log lines


def _money(s) -> Optional[float]:
    m = re.search(r"\$\s*([\d,]+(?:\.\d+)?)", str(s or ""))
    return float(m.group(1).replace(",", "")) if m else None


def _qty(text) -> Optional[int]:
    nums = [int(n) for n in re.findall(r"\d+", str(text or ""))]
    return sum(nums) or None


def _date(s) -> Optional[dt.date]:
    try:
        m, d, y = (int(x) for x in str(s).strip().split()[0].split("/"))
        return dt.date(y, m, d)
    except (ValueError, IndexError):
        return None


def _weeks(text) -> Dict[str, int]:
    """'WE 11.22: 2 · WE 11.29: 1' -> {'WE 11.22': 2, 'WE 11.29': 1}"""
    return {m.group(1): int(m.group(2))
            for m in re.finditer(r"(WE \d+\.\d+):\s*(\d+)", str(text or ""))}


def _weeks_text(d: Dict[str, int]) -> str:
    return " · ".join(f"{k}: {v}" for k, v in d.items() if v)


def _splits(note) -> List[Tuple[str, float]]:
    """'Safiya gets 70%, LEO gets 35%' / '… and Leo 35% of the commission'."""
    out = []
    for m in re.finditer(r"([A-Za-z][A-Za-z'\-]+)\s+(?:gets\s+)?(\d+(?:\.\d+)?)\s*%", str(note or "")):
        out.append((m.group(1), float(m.group(2)) / 100))
    return out


#: on a share-of-payout split, these reps keep the FULL payout % on their end
#: (not reduced by the other person's share) — Maud 2026-12-03: Safiya gets
#: 70% on the sales shared with Leo; Leo stays 35% of the 70%.
SPLIT_FULL_RATE = {"safiya mahmoud"}


#: DD products that stay with the rep the sale is under, never transferred
LEADER_KEEPS = ("tier volume bonus",)


def leader_keeps(rec) -> bool:
    return any(k in str(rec.get("Product") or "").lower() for k in LEADER_KEEPS)


def split_pay(who, rev) -> List[Tuple[str, str, float]]:
    """[(person, label, $)] for a split note.

    %s adding up to more than 100% ("Safiya gets 70%, Leo gets 35%"): the
    biggest % is the payout on the revenue, the others are shares OF that
    payout, and the biggest-% person gets the rest (Maud 2026-12-02: $300 ->
    $210 payout, Leo 35% = $73.50, Safiya $136.50). Otherwise each % is of
    the revenue, as before."""
    if len(who) > 1 and sum(p for _m, p in who) > 1.0001:
        top = max(range(len(who)), key=lambda i: who[i][1])
        rate = who[top][1]
        payout = round(rev * rate, 2)
        out, given = [None] * len(who), 0.0
        for i, (m, p) in enumerate(who):
            if i != top:
                amt = round(payout * p, 2)
                given += amt
                out[i] = (m, f"{p:.0%} of {rate:.0%}", amt)
        if " ".join(str(who[top][0]).lower().split()) in SPLIT_FULL_RATE:
            out[top] = (who[top][0], f"{rate:.0%}", payout)
        else:
            rest = round(payout - given, 2)
            share = rest / payout if payout else 0
            out[top] = (who[top][0], f"{share:.0%} of {rate:.0%}", rest)
        return out
    return [(m, f"{p:.0%}", round(rev * p, 2)) for m, p in who]


def load(sheet_id: str = C.ALL_IN_ONE_ID):
    from automations.recruiting_report.fill import open_by_key
    ws = open_by_key(sheet_id).worksheet(C.TAB_TRANSFERS)
    values = ws.get_values()
    return ws, values


def _col(header, label) -> int:
    lab = nrm(label)
    for i, h in enumerate(header):
        if lab in nrm(h):
            return i
    raise KeyError(f"{C.TAB_TRANSFERS!r} has no {label!r} column")


#: Spectrum's file has the customer as first initial + last name ("D MARTIN").
#: The form's sale date can be a few days off the DD's; an account match isn't
#: held to it.
SPECTRUM_DAYS = 7
#: "Eric" / "Erick": how alike a customer's two spellings must be (same rep, same
#: sale date) to go to Transfers to Check instead of being skipped silently.
NEAR_NAME = 0.85


def spectrum_hits(cust, acct, sale, reps, edited):
    """Edited indexes of the Spectrum lines a form row is about: same first
    initial + last name, under one of `reps`, and the same account or a sale
    date within SPECTRUM_DAYS (Maud 2026-12-23: Spectrum transfers were missed).
    reps None = under anyone, to spot a sale the DD has under someone else."""
    want = nrm(cust).split()
    if len(want) < 2:
        return []
    acct = re.sub(r"\D", "", str(acct or ""))
    out = []
    for i, d in enumerate(edited):
        if d.get("_src") != "Spectrum":
            continue
        have = nrm(d.get("Customer Name", "")).split()
        # "C RUVALCABA SANTANA" = Carlos Ruvalcaba Santana; a middle name on
        # the form is fine as long as the whole DD surname is its ending
        if len(have) < 2 or len(have[0]) != 1 or have[0] != want[0][0] \
                or want[1:][-len(have[1:]):] != have[1:]:
            continue
        rep = d["Rep Full Name"]
        if reps is not None and not any(match_person(r, [rep])[0] or nrm(r) == nrm(rep) for r in reps):
            continue
        dd = _date(d.get("Sale Date"))
        same_acct = len(acct) >= 10 and acct == str(d.get("_acct") or "")
        if same_acct or (sale and dd and abs((dd - sale).days) <= SPECTRUM_DAYS):
            out.append(i)
    return out


def plan(values, edited, roster, week_label: str, run_date: dt.date,
         held=frozenset()) -> Plan:
    """Work out what to apply this week. edited: the Edited records (with
    '_spe' / '_ctype'); roster: rep names to resolve form names against;
    held: name keys of new starts held this week (their bonuses still land on
    their row and carry with them)."""
    P = Plan()
    header = [str(h) for h in values[0]]
    c_to, c_from = _col(header, C.TR_TO_REP), _col(header, C.TR_FROM_REP)
    c_date, c_cust = _col(header, C.TR_SALE_DATE), _col(header, C.TR_CUSTOMER)
    c_notes, c_qty = _col(header, "Notes"), _col(header, "Quantity")
    c_status = _col(header, "Status")
    c_weeks = next((i for i, h in enumerate(header) if WEEKS_HEADER.lower() in h.lower()), None)
    c_kind = next((i for i, h in enumerate(header) if "splitting of commission" in h.lower()), None)
    c_nsname = next((i for i, h in enumerate(header) if "split this with a new start" in h.lower()), None)

    by_cust = collections.defaultdict(list)
    for i, d in enumerate(edited):
        for k in customer_keys(d.get("Customer Name", "")):
            by_cust[k].append(i)

    seen = set()
    halved = {}                    # lines already split 50% -> units asked for so far
    for n, raw in enumerate(values[1:], start=2):
        cells = [str(c) for c in raw] + [""] * (len(header) + 2 - len(raw))
        to_rep, frm = cells[c_to].strip(), cells[c_from].strip()
        cust, notes = cells[c_cust].strip(), cells[c_notes].strip()
        status = cells[c_status].strip().upper()
        weeks = _weeks(cells[c_weeks] if c_weeks is not None else "")
        this_week_done = week_label in weeks
        # QUIT: never applied, not even again in the week it was paid (Maud
        # 2026-12-03: Carmen / Kaylon quit — the sale stays with the DD rep)
        # CHECKED: Maud looked at it and handled it by hand (2026-12-09) — never
        # applied, never listed on Transfers to Check again
        if status in ("QUIT", "CHECKED") or (status in DONE and not this_week_done):
            continue
        if "test" in to_rep.lower() or "test" in frm.lower() or not cust:
            continue
        before = sum(v for k, v in weeks.items() if k != week_label)
        ns_split = c_kind is not None and is_ns_split(cells[c_kind])
        is_bonus = "bonus" in to_rep.lower() and not ns_split
        # "70% gross revenue bonus" — a % of the sale, not a $ amount (12/2)
        pct_m = re.search(r"(\d+(?:\.\d+)?)\s*%", to_rep) if is_bonus and not _money(to_rep) else None
        split = [] if ns_split else _splits(notes)
        # "Ns quit want 100% of all units" on a 100% transfer is not a split
        # between people (Maud 2026-12-22): it goes to "Your Name" in full
        if c_kind is not None and "100%" in cells[c_kind]:
            split = [x for x in split if x[1] < 1]
        qty = _qty(cells[c_qty])
        rate = None
        if is_bonus and not pct_m:
            m = re.search(r"\$\s*([\d.]+)\s*[x×]\s*(\d+)", notes, re.I)
            if m:
                rate, qty = float(m.group(1)), int(m.group(2))
            else:
                total = _money(to_rep)
                rate = (total / qty) if (total and qty) else total

        def check(why):
            P.checks.append([n, cells[0], to_rep, frm, cust, cells[c_qty].strip(),
                             notes, why])

        # same customer + same order (SPM) + same kind = submitted twice
        spm = re.sub(r"\D", "", cells[_col(header, C.TR_SPM)])[-9:]
        dkey = (tuple(sorted(customer_keys(cust))), nrm(frm), is_bonus, bool(split),
                spm or nrm(cells[c_qty]))
        if dkey in seen:          # Maud 2026-12-09: duplicates can be disregarded —
            P.applied.append(f"r{n} {cust}: duplicate submission, skipped")   # not to check
            continue
        seen.add(dkey)

        hits = []
        for k in customer_keys(cust):
            hits = by_cust.get(k, [])
            if hits:
                break
        # Maud 2026-12-16: a transfer needs the customer AND who the sale is
        # under to match. Same customer under someone else: on the same sale
        # date -> Transfers to Check; on another date -> a sale for another
        # week (not checked, waits like any sale not on the DD yet).
        sale = _date(cells[c_date])
        # an ATT customer under the wrong rep never hides the Spectrum sale
        sp = spectrum_hits(cust, cells[_col(header, C.TR_SPM)], sale, (frm, to_rep), edited)
        if sp:
            hits = sp
        elif not hits:                            # there, but under someone else?
            hits = [i for i in spectrum_hits(cust, "", sale, None, edited)
                    if _date(edited[i].get("Sale Date")) == sale]
        if not hits:                              # one letter off is worth a look
            near = sorted({edited[i]["Customer Name"] for i in range(len(edited))
                           if edited[i].get("_src") != "Spectrum"
                           and sale and _date(edited[i].get("Sale Date")) == sale
                           and similar(cust, edited[i].get("Customer Name", "")) >= NEAR_NAME
                           and match_person(frm, [edited[i]["Rep Full Name"]])[0]})
            if near:
                check(f"DD spells this customer {', '.join(map(repr, near))} — same sale date and "
                      "rep; fix the name on the form if it's the same person")
                continue
        if hits:
            under = [i for i in hits
                     if match_person(frm, [edited[i]["Rep Full Name"]])[0]
                     or nrm(frm) == nrm(edited[i]["Rep Full Name"])
                     # already under the person asking -> nothing to move (r336)
                     or match_person(to_rep, [edited[i]["Rep Full Name"]])[0]]
            if not under:
                same_day = [i for i in hits if sale and _date(edited[i].get("Sale Date")) == sale]
                if same_day:
                    reps_ = sorted({edited[i]["Rep Full Name"] for i in same_day})
                    check(f"DD has this sale under {', '.join(map(repr, reps_))}, not {frm!r}")
                    continue
                hits = []                         # another week's sale
            else:
                hits = under
        full = {str(edited[i]["Customer Name"]).strip().lower() for i in hits}
        if len(full) > 1:                         # exact customer name wins (Caleb Cossio)
            want = " ".join(str(cust).lower().split())
            exact = [i for i in hits if " ".join(str(edited[i]["Customer Name"]).lower().split()) == want]
            if not exact:
                check(f"customer name matches more than one DD customer under {frm!r}: {sorted(full)}")
                continue
            hits = exact
            full = {want}
        units = len({edited[i].get("_spe") for i in hits
                     if edited[i].get("_ctype") == "Base" and edited[i].get("_spe")})
        if not hits or not units:
            sale = _date(cells[c_date])
            if not before and sale and (run_date - sale).days >= CANCEL_AFTER_DAYS:
                P.updates[n] = (CANCELLED, _weeks_text(weeks))
                P.applied.append(f"r{n} {cust}: not activated {CANCEL_AFTER_DAYS}+ days -> CANCELLED")
            continue

        dd_rep = edited[hits[0]]["Rep Full Name"]
        # the leader's own tier bonus stays with them: only the sale itself
        # is transferred / shared (Maud 2026-12-03: Carmen gets the Internet
        # 1000, Willie keeps the Tier Volume Bonus)
        hits = [i for i in hits if not leader_keeps(edited[i])]
        if qty:
            units = min(units, max(qty - before, 0)) or units
        if units == 0:
            continue

        if ns_split:
            a, acands = match_person(to_rep, roster)
            if not a:
                check(f"50% split: can't tell who {to_rep!r} is"
                      + (f" (could be {acands})" if acands else ""))
                continue
            if not match_person(frm, [dd_rep])[0] and nrm(dd_rep) != nrm(a):
                check(f"50% split: DD has this sale under {dd_rep!r}, not {frm!r}")
                continue
            nsn = cells[c_nsname].strip() if c_nsname is not None else ""
            nsm = (match_person(nsn, roster)[0]
                   if nsn and nrm(nsn) not in ("yes", "no", "y", "n") else None)
            if nrm(a) == nrm(dd_rep) and not (nsm and nrm(nsm) != nrm(dd_rep)):
                check("50% split: 'Your Name' is who the sale is already under — "
                      "who is the other person?")
                continue
            if nrm(a) == nrm(dd_rep):
                a = nsm
            # a 2nd form for the same customer (one per order)
            # finds the same DD lines: never halve them twice (2026-12-29)
            lines = {edited[i].get("_spe") for i in hits if edited[i].get("_ctype") == "Base"}
            fresh = [i for i in hits if i not in halved]
            if not fresh:
                asked = max(halved[i] for i in hits)
                if asked >= len(lines):           # its product isn't on the DD yet
                    P.applied.append(f"r{n} {cust}: already split by another form, waits")
                    continue
                P.applied.append(f"r{n} {cust}: 50% split already applied by another form")
            else:
                asked = 0
                P.ns_splits.append((fresh, a, dd_rep, nsm,
                                    [n, cells[0], to_rep, frm, cust, cells[c_qty].strip(), notes]))
                P.applied.append(f"r{n} {cust}: 50% split {a} / {dd_rep}")
            for i in hits:
                halved[i] = asked + (qty or units)
        elif split:
            who = []
            for first, pct in split:
                m, cands = match_person(first, roster)
                if not m:
                    who = None
                    check(f"split: can't tell who {first!r} is"
                          + (f" (could be {cands})" if cands else ""))
                    break
                who.append((m, pct))
            if who is None:
                continue
            rev = sum(edited[i]["Total $ to ICD"] for i in hits)
            pays = split_pay(who, rev)
            full = [m for (m, _p), (_m, label, _a) in zip(who, pays)
                    if " ".join(str(m).lower().split()) in SPLIT_FULL_RATE
                    and "of" not in label]
            if full:
                # Maud 2026-12-03: not shared on her end — the sales stay hers,
                # paid at the full rate like a "70% gross revenue bonus"; the
                # others still get their share as a split line
                rate = max(p_ for _m, p_ in who)
                P.rate_lines.append((list(hits), rate, full[0]))
            else:
                P.split.extend(hits)
            for m, label, amt in pays:
                if m not in full:
                    P.bonuses.append((m, f"{cust.title()} split {label}", amt))
            P.applied.append(f"r{n} {cust}: split {who} of ${rev:,.2f}")
        elif pct_m:
            earner, cands = match_person(frm, roster)
            if not earner:
                check(f"bonus earner {frm!r} not found"
                      + (f" (could be {cands})" if cands else ""))
                continue
            pct = float(pct_m.group(1)) / 100
            P.rate_lines.append((list(hits), pct, earner))
            P.applied.append(f"r{n} {cust}: {pct:.0%} rate -> {earner} ({units} line(s))")
        elif is_bonus:
            earner, cands = match_person(frm, roster)
            if not earner:
                check(f"bonus earner {frm!r} not found"
                      + (f" (could be {cands})" if cands else ""))
                continue
            if rate is None:
                check("bonus amount not readable")
                continue
            amt = round(rate * units, 2) if qty else round(rate, 2)
            P.bonuses.append((earner, f"{cust.title()} bonus", amt))
            P.applied.append(f"r{n} {cust}: ${amt:,.2f} bonus -> {earner} ({units} line(s))")
        else:
            dst, dcands = match_person(to_rep, roster)
            if not dst:
                check(f"can't tell who {to_rep!r} is"
                      + (f" (could be {dcands})" if dcands else ""))
                continue
            src, _ = match_person(frm, [dd_rep])
            if nrm(dd_rep) == nrm(dst):
                P.applied.append(f"r{n} {cust}: already under {dst}")
            elif not src:
                check(f"DD has this sale under {dd_rep!r}, not {frm!r}")
                continue
            else:
                for i in hits:
                    P.moves.append((i, dst, f"Transferred from {dd_rep}"))
                P.applied.append(f"r{n} {cust}: {dd_rep} -> {dst} ({units} line(s))")

        weeks[week_label] = units
        got = before + units
        status = PAID if (not qty or got >= qty) else f"PARTIALLY ({got} of {qty})"
        P.updates[n] = (status, _weeks_text(weeks))
    return P


def write(ws, values, updates: Dict[int, Tuple[str, str]]) -> int:
    """Status (L) and Paid Weeks (next free column, header added once)."""
    from gspread.utils import rowcol_to_a1
    header = [str(h) for h in values[0]]
    c_status = _col(header, "Status")
    c_weeks = next((i for i, h in enumerate(header) if WEEKS_HEADER.lower() in h.lower()), None)
    data = []
    if c_weeks is None:
        c_weeks = len(header)
        data.append({"range": rowcol_to_a1(1, c_weeks + 1), "values": [[WEEKS_HEADER]]})
    for n, (status, weeks) in sorted(updates.items()):
        data.append({"range": rowcol_to_a1(n, c_status + 1), "values": [[status]]})
        data.append({"range": rowcol_to_a1(n, c_weeks + 1), "values": [[weeks]]})
    if data:
        ws.batch_update(data, value_input_option="RAW")
    include_in_table(ws, c_weeks)
    return len(updates)


def include_in_table(ws, col: int) -> bool:
    """The tab is a Google Sheets table (its filter hides PAID / CANCELLED /
    QUIT). Widen the table to take in `col` (0-based) so Paid Weeks sits inside
    the filter (Maud 2026-11-24). Keeps the table's sort and filters."""
    sh = ws.spreadsheet
    meta = sh.fetch_sheet_metadata(
        {"fields": "sheets(properties(sheetId),tables,bandedRanges(bandedRangeId,range))"})
    for sheet in meta["sheets"]:
        if sheet["properties"]["sheetId"] != ws.id:
            continue
        for t in sheet.get("tables", []):
            rng = t["range"]
            if rng["startColumnIndex"] != 0 or rng["endColumnIndex"] > col:
                continue
            props = t.get("columnProperties", [])
            have = {p.get("columnIndex", 0) for p in props}
            for c in range(rng["endColumnIndex"], col + 1):
                if c not in have:
                    props.append({"columnIndex": c,
                                  "columnName": WEEKS_HEADER if c == col else f"Column {c + 1}"})
            rng = dict(rng, endColumnIndex=col + 1)
            # Sheets bands a column typed next to a table on its own; that
            # banding blocks the table from growing over it — drop it first.
            reqs = [{"deleteBanding": {"bandedRangeId": b["bandedRangeId"]}}
                    for b in sheet.get("bandedRanges", [])
                    if b["bandedRangeId"] != int(t["tableId"])
                    and b["range"]["startColumnIndex"] >= t["range"]["endColumnIndex"]
                    and b["range"]["endColumnIndex"] <= col + 1]
            sh.batch_update({"requests": reqs + [{"updateTable": {
                "table": {"tableId": t["tableId"], "range": rng, "columnProperties": props},
                "fields": "range,columnProperties"}}]})
            return True
    return False
