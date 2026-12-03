"""Lucy's PNL vs the one Jairo's office made by hand -- ONE test (Eve 2026-12-03).

Jairo's Mac (icd_alerts/pnl.py, BACKTEST_*) exports from Apex the weeks his
office already did by hand and sends what each person on that hand-made
sheet got paid, SEALED to a key that lives only on this computer:

    ~/.config/lucy-pnl-test/private.pem     (never in the repo)

This opens those rows (relay workbook > 'ICD Faults', stage
probe-pnl-test-YY-MM-DD), lines them up with the hand-made tab ('All In One -
Jairo NDS' > 'PNL 2025', READ ONLY), and shows them side by side.

    python -m automations.owner_pnl.backtest              # dry run: prints + CSV in output/
    python -m automations.owner_pnl.backtest --write      # tab 'Lucy PNL (prueba)' in the SANDBOX copy
    python -m automations.owner_pnl.backtest --cleanup    # delete the sealed rows from ICD Faults

The official sheet is only ever read. Writes go to the SANDBOX copy only.
"""
from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import hashlib
import json
import re
import sys
import zlib
from pathlib import Path
from typing import Dict, List, Optional

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "automations"))

from automations.icd_alerts import pnl as P  # noqa: E402

KEY_PATH = Path.home() / ".config" / "lucy-pnl-test" / "private.pem"
RELAY_BOOK = "1_5YGHhZ0gCYVZzHl7TPnP-6_75xaI0kcjPinQdVTlKg"
FAULTS_TAB = "ICD Faults"
OFFICE = "jairo15"
HAND_BOOK = "1fIQr4JebO5mmdUM-l311N7bLvOoWCQ9Y21oiBnIlqRA"     # official: READ ONLY
HAND_TAB = "PNL 2025"
SANDBOX_BOOK = "17mcvI-RDePxHSD7D4cgQs4yZtr2Dv3P6jltdDB-8h9g"  # 'SANDBOX - All In One - Jairo NDS (PNL Lucy test)'
OUT_TAB = "Lucy PNL (prueba)"
TAX = 1.12
OUT_DIR = REPO / "output" / "owner_pnl"


def _open(key: str):
    from recruiting_report.fill import open_by_key
    return open_by_key(key)


def unseal(text: str, pem: bytes) -> Dict:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    key = serialization.load_pem_private_key(pem, None)
    k = key.key_size // 8
    blob = base64.b64decode(text[len(P.BACKTEST_SEAL):])
    pad = padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                       algorithm=hashes.SHA256(), label=None)
    raw = b"".join(key.decrypt(blob[i:i + k], pad) for i in range(0, len(blob), k))
    return json.loads(zlib.decompress(raw))


def sealed_rows(ws) -> List[Dict]:
    """[{'row': n, 'week': iso, 'summary': .., 'detail': ..}] for this office."""
    out = []
    for i, r in enumerate(ws.get_all_values()):
        if len(r) > 4 and r[0] == OFFICE and r[2].startswith(P.BACKTEST_STAGE + "-"):
            out.append({"row": i + 1, "stage": r[2], "summary": r[3], "detail": r[4]})
    return out


def _money(s) -> float:
    return P._num(s)


def hand_weeks(values, wanted: List[dt.date]) -> Dict[str, Dict[str, Dict]]:
    """{week iso: {name: {'in', 'paid', 'pl'}}} off 'PNL 2025' (row 1 'WE m/d',
    3 columns a week; names in C/D). Found by header, never by index."""
    head = values[0]
    out: Dict[str, Dict[str, Dict]] = {}
    for we in wanted:
        label = "WE %d/%d" % (we.month, we.day)
        if label not in head:
            continue
        j = head.index(label)
        rows = {}
        for r in values[2:]:
            if len(r) <= j + 2 or not re.search(r"[A-Za-z]", (r[2] + r[3])):
                continue
            name = re.sub(r"\s+", " ", ("%s %s" % (r[2], r[3])).strip())
            if name.startswith("$") or not name:
                continue
            got = {"in": _money(r[j]), "paid": _money(r[j + 1]), "pl": _money(r[j + 2])}
            if any(got.values()):
                rows[name] = got
        out[we.isoformat()] = rows
    return out


def _match(name: str, pool) -> Optional[str]:
    keys = P._name_keys(name)
    for other in pool:
        if keys & P._name_keys(other):
            return other
    return None


def compare(lucy: Dict, hand: Dict[str, Dict]) -> List[List]:
    """Rows: name, hand in, hand paid, lucy paid, diff paid, hand P/L,
    lucy P/L (hand in - lucy paid x 1.12), diff P/L, note."""
    people = {}
    for sec, name, f in lucy.get("people", []):
        p = people.setdefault(name, {"paid": 0.0, "sec": sec})
        p["paid"] += float(f.get("Gross Pay") or 0)
    rows, used = [], set()
    for name in sorted(set(hand) | set(people)):
        if name in used:
            continue
        if name in hand:
            other = _match(name, [n for n in people if n not in used])
            h, l = hand[name], people.get(other or "", None)
            used.add(name)
        else:
            other = _match(name, [n for n in hand if n not in used])
            if other:
                continue        # will come up under the hand-sheet name
            h, l = None, people[name]
        if other:
            used.add(other)
        hin = h["in"] if h else 0.0
        lp = l["paid"] if l else 0.0
        lpl = round(hin - lp * TAX, 2)
        note = ("only on hand sheet" if not l else
                "only in Apex (%s)" % l["sec"] if not h else
                "ok" if abs(h["paid"] - lp) < 0.01 else "PAID DIFFERS")
        rows.append([name, hin, h["paid"] if h else "", lp if l else "",
                     round(lp - h["paid"], 2) if (h and l) else "",
                     h["pl"] if h else "", lpl,
                     round(lpl - h["pl"], 2) if h else "", note])
    return rows


HEAD = ["Name", "Brought In (hand)", "Got Paid (hand)", "Got Paid (Lucy, Apex gross)",
        "Paid diff", "Profit/Loss (hand)", "Profit/Loss (Lucy)", "P/L diff", "Check"]


def build(pem: bytes, log=print):
    faults = _open(RELAY_BOOK).worksheet(FAULTS_TAB)
    rows = sealed_rows(faults)
    if not rows:
        log("no sealed rows from %s yet" % OFFICE)
        return [], rows
    weeks = {}
    for r in rows:
        want = re.search(r"sealed ([0-9a-f]{12})", r["summary"])
        if want and P._digest(r["detail"]) != want.group(1):
            log("%s: sealed text did NOT arrive whole -- skipped" % r["stage"])
            continue
        body = unseal(r["detail"], pem)
        weeks[body["week"]] = body
    hand = hand_weeks(_open(HAND_BOOK).worksheet(HAND_TAB).get_all_values(),
                      [dt.date.fromisoformat(w) for w in weeks])
    blocks = []
    for we in sorted(weeks):
        cmp_rows = compare(weeks[we], hand.get(we, {}))
        blocks.append((we, weeks[we], cmp_rows))
        ok = sum(1 for r in cmp_rows if r[-1] == "ok")
        log("WE %s (Apex %s): %d people, %d same pay, %d differ, %d only hand, %d only Apex"
            % (we, "-".join(weeks[we].get("period") or ["?"]), len(cmp_rows), ok,
               sum(1 for r in cmp_rows if r[-1] == "PAID DIFFERS"),
               sum(1 for r in cmp_rows if r[-1] == "only on hand sheet"),
               sum(1 for r in cmp_rows if r[-1].startswith("only in Apex"))))
    return blocks, rows


def grid(blocks) -> List[List]:
    out = [["Lucy PNL test vs the hand-made 'PNL 2025' -- %s" % dt.date.today().isoformat()]]
    for we, body, rows in blocks:
        out += [[], ["WE %s" % we, "Apex period %s" % " - ".join(body.get("period") or ["?"])], HEAD]
        out += rows
        tot = lambda i: round(sum(r[i] for r in rows if isinstance(r[i], (int, float))), 2)  # noqa: E731
        out.append(["TOTAL", tot(1), tot(2), tot(3), tot(4), tot(5), tot(6), tot(7), ""])
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="write the SANDBOX tab")
    ap.add_argument("--cleanup", action="store_true",
                    help="delete the sealed rows from ICD Faults")
    a = ap.parse_args(argv)
    if a.cleanup:
        ws = _open(RELAY_BOOK).worksheet(FAULTS_TAB)
        rows = sealed_rows(ws)
        for r in sorted(rows, key=lambda r: -r["row"]):
            ws.delete_rows(r["row"])
        print("deleted %d sealed row(s)" % len(rows))
        return 0
    blocks, _ = build(KEY_PATH.read_bytes())
    if not blocks:
        return 1
    g = grid(blocks)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / ("lucy-pnl-test-%s.csv" % dt.date.today().isoformat())
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(g)
    print("saved %s" % path)
    if a.write:
        book = _open(SANDBOX_BOOK)
        try:
            ws = book.worksheet(OUT_TAB)
            ws.clear()
        except Exception:  # noqa: BLE001 -- first write
            ws = book.add_worksheet(OUT_TAB, rows=max(len(g) + 10, 100), cols=12)
        ws.update(values=g, range_name="A1", value_input_option="USER_ENTERED")
        print("wrote %d rows to '%s' in the SANDBOX" % (len(g), OUT_TAB))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
