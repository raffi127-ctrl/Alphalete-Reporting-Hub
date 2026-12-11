"""Remember each internet line's package while Tableau still shows it.

Why (JD, 2026-12-11): on the ATT Order Log, activated internets read
"NEW INT - nan". Tableau's ORDERLOG ("A.Order Log", ATTTRACKER2_1-D2D) blanks
the Package field the moment a line goes Active — checked 12/11 across the
whole org, Nov 25 → Dec 11: 5,774 Active internets, every one with Package
empty; 6,036 Scheduled, every one with it filled. No other column in the
export carries the speed. Reps are paid off that cell.

So every order-log pull records Package for every line that still has one
(the WHOLE org's raw crosstab, not just the office being run, so any Lucy
running any office's order log learns them all), and lines that arrive with
Package blank get it back from here.

Keys: the line id (spe.Name, e.g. SPE-09602058) when the export has it, and
SPM number + product type as a fallback for views that don't carry spe.Name.

The memory only ever grows; it lives in output/ (git-ignored), one file per
machine. A line that was already Active before this existed has nothing to
remember — it keeps saying "(no package in Tableau)".

    python -m automations.uploaded.package_memory --show SPE-09602058
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path
from typing import Dict, Optional

MEMORY_PATH = (Path(__file__).resolve().parents[2] / "output"
               / "order_log_package_memory.json")

LINE_ID = "spe.Name"
SPM = "sp.SPM Number"
PHONE = "sp.Customer Phone"
PRODUCT = "Product Type (Broken Out)"
PACKAGE = "Package"


def _clean(v) -> str:
    if v is None:
        return ""
    try:
        if v != v:          # NaN
            return ""
    except Exception:
        pass
    s = str(v).strip()
    return "" if s.lower() in ("nan", "null", "none") else s


def _digits(v) -> str:
    return "".join(ch for ch in _clean(v) if ch.isdigit())


def _keys(line_id, spm, product, phone=None) -> list:
    """Most exact first. The int* keys ignore NEW vs UPGRADE and the SPM
    prefix so a SaraPlus row (Order ID, Phone, 'Internet Package') can match
    a Tableau line too."""
    out = []
    lid = _clean(line_id)
    if lid:
        out.append("id:" + lid.upper())
    sp, pt = _clean(spm), _clean(product).upper()
    if sp and pt:
        out.append("spm:{}|{}".format(sp.upper(), pt))
    if "INTERNET" in pt:
        d = _digits(spm)
        if d:
            out.append("intspm:" + d)
        ph = _digits(phone)[-10:]
        if len(ph) == 10:
            out.append("intphone:" + ph)
    return out


def _col(df, name):
    return df[name] if name in df.columns else [None] * len(df)


def load(path: Optional[Path] = None) -> Dict[str, str]:
    path = path or MEMORY_PATH
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(mem: Dict[str, str], path: Optional[Path] = None) -> None:
    path = path or MEMORY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    # Merge with what's on disk right now so two runs at once never drop
    # each other's entries (grow-only).
    merged = load(path)
    merged.update(mem)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False, sort_keys=True)
        os.replace(tmp, str(path))
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def learn(df, path: Optional[Path] = None) -> int:
    """Record Package for every row of a RAW-header frame that has one.
    Returns how many keys were new or changed. Never raises."""
    try:
        if PACKAGE not in df.columns or PRODUCT not in df.columns:
            return 0
        mem = load(path)
        changed = {}
        for lid, sp, pt, ph, pk in zip(_col(df, LINE_ID), _col(df, SPM),
                                       df[PRODUCT], _col(df, PHONE),
                                       df[PACKAGE]):
            pk = _clean(pk)
            if not pk:
                continue
            for k in _keys(lid, sp, pt, ph):
                if mem.get(k) != pk:
                    changed[k] = pk
        if changed:
            _save(changed, path)
        return len(changed)
    except Exception as e:  # the order log must never die over its memory
        print(f"  (package memory: could not record — {e})")
        return 0


def learn_from_csv(csv_path: Path, path: Optional[Path] = None) -> int:
    """Same as learn(), straight off a Tableau UTF-16 crosstab file."""
    try:
        import pandas as pd
        with open(csv_path, "r", encoding="utf-16") as f:
            lines = f.readlines()
        h = next((i for i, ln in enumerate(lines)
                  if "\t" in ln and any(c.strip().strip('"') == "Rep"
                                        for c in ln.split("\t"))), None)
        if h is None:
            return 0
        df = pd.read_csv(csv_path, encoding="utf-16", sep="\t", skiprows=h,
                         dtype=str, low_memory=False)
        df.columns = [str(c).strip() for c in df.columns]
        return learn(df, path)
    except Exception as e:
        print(f"  (package memory: could not read {csv_path} — {e})")
        return 0


def fill_blanks(df, path: Optional[Path] = None) -> int:
    """Put the remembered package into rows whose Package is blank.
    Edits df in place (RAW headers). Returns how many rows were filled."""
    try:
        if PACKAGE not in df.columns or PRODUCT not in df.columns:
            return 0
        mem = load(path)
        if not mem:
            return 0
        new_vals, n = [], 0
        for lid, sp, pt, ph, pk in zip(_col(df, LINE_ID), _col(df, SPM),
                                       df[PRODUCT], _col(df, PHONE),
                                       df[PACKAGE]):
            got: Optional[str] = None
            if not _clean(pk):
                got = next((mem[k] for k in _keys(lid, sp, pt, ph)
                            if k in mem), None)
            if got:
                n += 1
                new_vals.append(got)
            else:
                new_vals.append(pk)
        if n:
            df[PACKAGE] = new_vals
        return n
    except Exception as e:
        print(f"  (package memory: could not fill — {e})")
        return 0


def _sara_get(row, *names) -> str:
    want = {n.replace(" ", "").lower() for n in names}
    for k, v in row.items():
        if str(k or "").replace(" ", "").lower() in want:
            return _clean(v)
    return ""


def learn_sara_rows(rows, path: Optional[Path] = None) -> int:
    """Seed the memory from SaraPlus Sales Order History rows (dicts):
    every row with an 'Internet Package' keys it by Order ID and by
    customer phone. SaraPlus never blanks the package on activation."""
    mem = load(path)
    changed = {}
    for r in rows:
        pk = _sara_get(r, "Internet Package")
        if not pk:
            continue
        for k in _keys(None, _sara_get(r, "Order ID"), "INTERNET",
                       _sara_get(r, "Phone", "Customer Phone")):
            if not (k.startswith("intspm:") or k.startswith("intphone:")):
                continue
            if mem.get(k) != pk:
                changed[k] = pk
    if changed:
        _save(changed, path)
    return len(changed)


def learn_from_raf_saraplus(days: int = 45) -> int:
    """Lucy 1 only (Raf's SaraPlus login lives there): pull Raf's Sales
    Order History for the last `days` days and seed the memory. This is how
    lines that went Active BEFORE the memory existed get their package back."""
    import csv
    import datetime as dt
    import io
    from automations.sp_order_log import raf_guest
    end = dt.date.today()
    start = end - dt.timedelta(days=days)
    data = raf_guest.pull(start, end)
    rows = list(csv.DictReader(io.StringIO(
        data.decode("utf-8-sig", errors="replace"))))
    with_pkg = sum(1 for r in rows if _sara_get(r, "Internet Package"))
    n = learn_sara_rows(rows)
    print(f"raf saraplus {start} -> {end}: {len(rows)} order(s), "
          f"{with_pkg} with an internet package, {n} key(s) new/changed")
    return n


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--show", help="line id (SPE-…) or SPM number to look up")
    ap.add_argument("--learn", help="a Tableau order-log crosstab .csv to learn from")
    ap.add_argument("--from-raf-saraplus", action="store_true",
                    help="Lucy 1: seed from Raf's SaraPlus Sales Order History")
    ap.add_argument("--days", type=int, default=45)
    a = ap.parse_args()
    if a.from_raf_saraplus:
        learn_from_raf_saraplus(a.days)
    if a.learn:
        print(f"learned {learn_from_csv(Path(a.learn))} package(s)")
    mem = load()
    print(f"{len(mem)} key(s) in {MEMORY_PATH}")
    if a.show:
        q = a.show.strip().upper()
        for k, v in sorted(mem.items()):
            if q in k:
                print(f"  {k} -> {v}")


if __name__ == "__main__":
    main()
