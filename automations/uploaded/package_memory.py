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

Tableau FIXED it 2026-12-14 (Gauraang): Package now stays after a line
activates (checked 12/15 Kash 0/0, 12/16 Aya 0/0). This stays as the fallback,
and when it has to act it DMs Eve (warn_if_tableau_blanks), so she can tell
Tableau it broke again (Eve 2026-12-16).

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


# Below this many blank internet packages in one log, it is a stray line, not
# Tableau blanking Package again. On 12/15-12/16 a good log had 0.
ALERT_MIN_BLANK = 5
EVE = "U088E2KJEV8"
ALERT_MARK_DIR = MEMORY_PATH.parent / "package_memory_alerts"


def alert_text(owner: str, filled: int, missing: int, internet: int) -> str:
    return ("Heads up: Tableau is blanking the internet Package on the Order "
            "Log again (%s: %d of %d internet line(s) came with no package). "
            "Lucy filled %d from memory, %d still show \"(no package in "
            "Tableau)\". Worth telling Gauraang it broke again."
            % (owner, filled + missing, internet, filled, missing))


def warn_if_tableau_blanks(owner: str, filled: int, missing: int,
                           internet: int, today=None, send=None) -> bool:
    """DM Eve (as Lucy) when an Order Log came with blank packages. Once a day
    per machine, the first office that shows it; never fails the run.
    Returns True when a DM went out."""
    import datetime as _dt
    blank = filled + missing
    if blank < ALERT_MIN_BLANK:
        return False
    today = today or _dt.date.today()
    mark = ALERT_MARK_DIR / ("%s.txt" % today.isoformat())
    if mark.exists():
        print("  (package memory: Eve already warned today)")
        return False
    text = alert_text(owner, filled, missing, internet)
    try:
        if send is None:
            from automations.icd_alerts.post import assert_posting_as_lucy
            from automations.shared import slack_metrics_post as smp
            assert_posting_as_lucy(log=print)
            cl = smp._client()
            ch = cl.conversations_open(users=EVE)["channel"]["id"]
            cl.chat_postMessage(channel=ch, text=text)
        else:
            send(text)
        ALERT_MARK_DIR.mkdir(parents=True, exist_ok=True)
        mark.write_text(owner, encoding="utf-8")
        print("  -> DM to Eve: Tableau is blanking packages again")
        return True
    except Exception as e:
        print(f"  (package memory: could not DM Eve — {e})")
        return False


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


def _from_display(v) -> str:
    """'NEW INT 1 GIG' / 'UPG INT - Internet 100' -> the bare package, so
    order_log._display_package can dress it again. '' for nan / no package."""
    s = _clean(v)
    for lead in ("NEW INT", "UPG INT"):
        if s.upper().startswith(lead):
            s = s[len(lead):].strip()
            if s.startswith("- "):
                s = s[2:].strip()
            break
    if "no package in" in s.lower():
        return ""
    return _clean(s)


def read_old_log(xlsx: Path) -> list:
    """(spm, product, package or '', order date) for every internet line of an
    Order Log .xlsx this machine already built. The header repeats inside each
    rep tab, so it is looked up by label every time."""
    import openpyxl
    out, seen = [], set()
    wb = openpyxl.load_workbook(str(xlsx), read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            at = None
            for row in ws.iter_rows(values_only=True):
                vals = [_clean(v) for v in row]
                if "SPM Number" in vals:
                    at = ({h: i for i, h in enumerate(vals) if h}
                          if "Package" in vals and "Product Type" in vals
                          else None)
                    continue
                if at is None:
                    continue

                def cell(name):
                    i = at.get(name)
                    return row[i] if i is not None and i < len(row) else None
                spm, pt = _clean(cell("SPM Number")), _clean(cell("Product Type"))
                if "INTERNET" not in pt.upper() or not _digits(spm):
                    continue
                pk = _from_display(cell("Package"))
                if (spm, pt, pk) in seen:
                    continue
                seen.add((spm, pt, pk))
                od = cell("Order Date")
                out.append((spm, pt, pk, od.date() if hasattr(od, "date")
                            else None))
    finally:
        wb.close()
    return out


SPLIT_DIR = Path(__file__).resolve().parents[2] / "output" / "order_log_split"


def _office_names() -> Dict[str, str]:
    """channel id -> owner, only to label the printout. Never raises."""
    try:
        from automations.office_metrics import offices as of
        return {o.channel_id: o.owner for o in of.OFFICES.values()
                if getattr(o, "channel_id", None)}
    except Exception:
        return {}


def _old_logs(split_dir: Path) -> Dict[str, list]:
    """{office: [(day, [xlsx, ...]), ...]} from output/order_log_split/
    <YYYY-MM-DD>/<channel>/reps/<letters>/<rep>.xlsx — the per-rep files the
    Slack thread is posted from. NOT ~/Downloads: macOS refuses a launchd job
    there (Lucy 4, 2026-12-12, "Operation not permitted")."""
    import datetime as dt
    logs: Dict[str, list] = {}
    if not split_dir.is_dir():
        return logs
    names = _office_names()
    for day_dir in split_dir.iterdir():
        try:
            day = dt.datetime.strptime(day_dir.name, "%Y-%m-%d").date()
        except ValueError:
            continue
        for ch in day_dir.iterdir():
            if not ch.is_dir() or ch.name == "reps":
                continue
            files = (sorted(ch.glob("reps/*/*.xlsx"))
                     or sorted(ch.glob("*.xlsx")))
            if files:
                logs.setdefault(names.get(ch.name, ch.name), []).append(
                    (day, files))
    return logs


def learn_from_old_logs(split_dir: Optional[Path] = None, days: int = 60,
                        path: Optional[Path] = None) -> dict:
    """Give already-Active lines their package back from the Order Logs this
    machine built while those lines were still pending (Eve, 2026-12-12: Kash's
    log had 382 of 606 internets with no package; the SaraPlus backfill is
    Raf's office only). No login, no Tableau, no Sheet, no Slack.

    For each office: read its newest log, list the lines with no package, then
    walk its older logs newest first until every one is found, the logs run
    out, or they predate the oldest missing order. Never overwrites a package
    already remembered. Returns {office: (internets, missing, recovered)}."""
    split_dir = split_dir or SPLIT_DIR
    logs = _old_logs(split_dir)
    if not logs:
        print(f"no old Order Logs in {split_dir}")
        return {}

    def read_day(files) -> list:
        rows = []
        for f in files:
            try:
                rows.extend(read_old_log(f))
            except Exception as e:
                print(f"  skipped {f.name} — {e}")
        return rows

    newest = max(d for ds in logs.values() for d, _ in ds)
    result = {}
    for office in sorted(logs):
        by_day = sorted(logs[office], key=lambda t: t[0], reverse=True)
        if (newest - by_day[0][0]).days > 3:
            continue                      # office no longer runs here
        rows = read_day(by_day[0][1])
        if not rows:
            continue
        lines = {(s, p) for s, p, _, _ in rows}
        mem = load(path)
        gaps = {}
        for s, p, pk, od in rows:
            if not pk and not any(k in mem for k in _keys(None, s, p)):
                gaps[(s, p)] = od
        missing, found, read, oldest = len(gaps), {}, 0, by_day[0][0]
        for day, files in by_day[1:]:
            if not gaps or (newest - day).days > days:
                break
            known = [d for d in gaps.values() if d]
            if len(known) == len(gaps) and day < min(known):
                break
            read, oldest = read + 1, day
            for s, p, pk, _ in read_day(files):
                if pk and (s, p) in gaps:
                    for k in _keys(None, s, p):
                        found.setdefault(k, pk)
                    del gaps[(s, p)]
        if found:
            _save(found, path)
        result[office] = (len(lines), missing, missing - len(gaps))
        print(f"  {office}: {len(lines)} internets, {missing} with no package, "
              f"{missing - len(gaps)} recovered, {len(gaps)} left "
              f"({read} older day(s) read, back to {oldest})")
    print("TOTAL: {} office(s), {} with no package, {} recovered".format(
        len(result), sum(r[1] for r in result.values()),
        sum(r[2] for r in result.values())))
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--show", help="line id (SPE-…) or SPM number to look up")
    ap.add_argument("--learn", help="a Tableau order-log crosstab .csv to learn from")
    ap.add_argument("--from-raf-saraplus", action="store_true",
                    help="Lucy 1: seed from Raf's SaraPlus Sales Order History")
    ap.add_argument("--from-old-logs", action="store_true",
                    help="seed from the Order Log .xlsx files this machine "
                         "already built (every office that runs here)")
    ap.add_argument("--days", type=int, default=45)
    a = ap.parse_args()
    if a.from_old_logs:
        learn_from_old_logs(days=a.days)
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
