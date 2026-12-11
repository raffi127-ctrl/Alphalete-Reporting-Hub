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


def _keys(line_id, spm, product) -> list:
    out = []
    lid = _clean(line_id)
    if lid:
        out.append("id:" + lid.upper())
    sp, pt = _clean(spm), _clean(product)
    if sp and pt:
        out.append("spm:{}|{}".format(sp.upper(), pt.upper()))
    return out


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
        ids = df[LINE_ID] if LINE_ID in df.columns else [None] * len(df)
        spms = df[SPM] if SPM in df.columns else [None] * len(df)
        for lid, sp, pt, pk in zip(ids, spms, df[PRODUCT], df[PACKAGE]):
            pk = _clean(pk)
            if not pk:
                continue
            for k in _keys(lid, sp, pt):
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
        ids = df[LINE_ID] if LINE_ID in df.columns else [None] * len(df)
        spms = df[SPM] if SPM in df.columns else [None] * len(df)
        new_vals, n = [], 0
        for lid, sp, pt, pk in zip(ids, spms, df[PRODUCT], df[PACKAGE]):
            got: Optional[str] = None
            if not _clean(pk):
                got = next((mem[k] for k in _keys(lid, sp, pt) if k in mem),
                           None)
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


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--show", help="line id (SPE-…) or SPM number to look up")
    ap.add_argument("--learn", help="a Tableau order-log crosstab .csv to learn from")
    a = ap.parse_args()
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
