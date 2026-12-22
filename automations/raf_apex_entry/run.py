"""Hand-typed admin / owner lines into Raf's Apex accounts (Admins, OS).

    python -m automations.raf_apex_entry.run --seed PATH   # Maud's Mac: put the request on Drive
    python -m automations.raf_apex_entry.run               # DRY RUN (default)
    python -m automations.raf_apex_entry.run --write       # save the lines in Apex

WHY (Maud 2026-12-22): Apex does not open outside the US, so while she travels
Lucy 4 enters the salary / net pay addition / bonus lines she dictates.

The repo is public and the queue is a shared sheet, so names and pay live only
in a private request file on Drive, next to the Raf Admin Pay workbook:
    {"week_ending": "YYYY-MM-DD",
     "lines": [{"account": "admins|os", "section": "office|owner", "name": "First Last",
                "set": {"Salary": 0, "NetPayAddition": 0, "CommissionBonus": 0},
                "note": "..."}]}
The full before / after goes back to a private report file there; the log has
counts only.

Safety: HAND-RUN ONLY. Same lock as raf_apex_payroll (only "save one line" can
leave; Submit Payroll can't). All-or-nothing planning: a missing person, a
closed week, or an amount / note already in Apex that differs stops the run
before anything is saved (Salary is the exception: changing it is the point).
Every line is read back, and the run stops at the first line where something
we did not set has changed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

from automations.raf_apex_payroll import apex as A
from automations.raf_apex_payroll import plan as PL

REQUEST = ("raf_apex_entry", "request")
REPORT = ("raf_apex_entry", "report")
REQUEST_NAME = "Raf Apex entry - request (Lucy uses this).json"
REPORT_NAME = "Raf Apex entry - last report (Lucy writes this).json"
SECTIONS = {"office": "OfficeAdminPayrollEntries", "owner": "OwnerPayrollEntries"}
SETTABLE = ("Salary", "NetPayAddition", "CommissionBonus")

# How Apex's own page saves a line: read from its page code, so the dry run
# shows whether admin / owner lines send anything our body does not.
SAVE_CODE_JS = """async () => {
  const urls = [...document.querySelectorAll('script[src]')].map(s => s.src)
      .filter(u => new URL(u).host.endsWith('herbjoyent.com'));
  const out = [];
  for (const u of urls) {
    let t = ''; try { t = await (await fetch(u)).text(); } catch (e) { continue; }
    let i = -1, n = 0;
    while ((i = t.indexOf('savePayrollEntry', i + 1)) >= 0 && n++ < 6)
      out.push(t.slice(Math.max(0, i - 300), i + 2000));
  }
  return out;
}"""


class Stop(RuntimeError):
    pass


def log(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


def find(line: dict, payroll: dict) -> dict:
    """The one Apex line with exactly this name in this section."""
    hits = [e for e in payroll.get(SECTIONS[line["section"]]) or []
            if PL.norm(PL.apex_full_name(e)) == PL.norm(line["name"])]
    if len(hits) != 1:
        raise Stop(f"{len(hits)} Apex lines match a requested name in {line['account']}/{line['section']}")
    return hits[0]


def target(line: dict) -> dict:
    t = dict(line["set"])
    bad = [k for k in t if k not in SETTABLE]
    if bad or not t or any(not isinstance(v, (int, float)) or v <= 0 for v in t.values()):
        raise Stop(f"bad request line ({bad or 'amounts must be above $0'})")
    if line.get("note"):
        t["Comments"] = line["note"]
    return t


def conflicts(e: dict, t: dict) -> list:
    """Fields that already hold something else (never overwritten)."""
    out = []
    for k, v in t.items():
        have = e.get(k)
        empty = not str(have or "").strip() if k == "Comments" else abs(PL._num(have)) < PL.CENT
        if k != "Salary" and not empty and not PL.same_value(k, have, v):
            out.append(k)
    return out


def wrong_after(before: dict, after: dict, t: dict) -> list:
    """Set fields that did not stick + inputs we did not set that moved."""
    bad = [k for k, v in t.items() if not PL.same_value(k, after.get(k), v)]
    inputs = set(PL.entry_body(before, {})) | {k for k in before if "Hours" in k or "Time" in k}
    return bad + [k for k in sorted(inputs - set(t)) if (before.get(k) or None) != (after.get(k) or None)]


def work(req: dict, write: bool, headless: bool, report: dict) -> None:
    we = dt.date.fromisoformat(req["week_ending"])
    report["code"] = []
    accounts = list(dict.fromkeys(l["account"] for l in req["lines"]))
    # First pass reads and checks EVERY account; only then does anything save.
    for phase in (["check", "save"] if write else ["check"]):
        for key in accounts:
            lines = [l for l in req["lines"] if l["account"] == key]
            corp = PL_CORPS()[key]
            with A.session(write=phase == "save", headless=headless, log=log, key=key) as ax:
                per = ax.period(corp, we)
                pid = int(per["PayrollID"])
                if per.get("Locked") or per.get("Complete"):
                    raise Stop(f"{key}: the week is already submitted or complete in Apex")
                pay = ax.payroll(pid)
                if not pay.get("CanUpdate", True):
                    raise Stop(f"{key}: this login cannot edit the week")
                if phase == "check" and not write:
                    report["code"] += ax.page.evaluate(SAVE_CODE_JS)
                for l in lines:
                    t, e = target(l), find(l, pay)
                    clash = conflicts(e, t)
                    row = {"phase": phase, "account": key, "payroll_id": pid, "name": l["name"],
                           "target": t, "conflicts": clash, "before": e, "body": PL.entry_body(e, t)}
                    report["lines"].append(row)
                    if clash:
                        report["conflicts"] += 1
                        continue
                    if phase == "check":
                        continue
                    if not all(PL.same_value(k, e.get(k), v) for k, v in t.items()):
                        ok, status = ax.save_entry(pid, row["body"])
                        if not ok:
                            raise Stop(f"{key}: Apex refused a line ({status})")
                    row["after"] = find(l, ax.payroll(pid))
                    row["wrong"] = wrong_after(e, row["after"], t)
                    if row["wrong"]:
                        raise Stop(f"{key}: a saved line reads back wrong ({', '.join(row['wrong'])})")
                    report["saved"] += 1
        if report["conflicts"]:
            raise Stop(f"{report['conflicts']} line(s) already hold a different amount or note; nothing overwritten")
    log(f"{'saved and checked ' + str(report['saved']) if write else 'dry run, would save ' + str(len(req['lines']))} "
        f"line(s), WE {we:%m/%d/%Y}. NOT submitted.")


def PL_CORPS() -> dict:
    from automations.raf_admin_pay.accounts import ACCOUNTS
    return {k: ACCOUNTS[k]["corp"] for k in ("admins", "os")}


def main(argv=None) -> int:
    from automations.raf_admin_pay import run as RAP
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=Path, help="put this request file on Drive, then stop")
    ap.add_argument("--write", action="store_true", help="save in Apex (default is a dry run)")
    ap.add_argument("--show", action="store_true", help="show the browser (debug)")
    a = ap.parse_args(argv)
    if a.seed:
        return RAP.seed_inc(a.seed, REQUEST, REQUEST_NAME, "application/json")
    svc = RAP._drive()
    f = RAP._find_inc(svc, REQUEST)
    if not f:
        log("STOPPED -- no request file on Drive (run --seed once)")
        return 1
    req = json.loads(RAP._download(svc, f["id"]).decode("utf-8-sig"))
    report = {"at": dt.datetime.now().isoformat(timespec="seconds"), "write": a.write,
              "week_ending": req["week_ending"], "saved": 0, "conflicts": 0, "lines": [], "result": "ok"}
    rc = 0
    try:
        work(req, a.write, not a.show, report)
    except Exception as e:  # noqa: BLE001 -- the report must still be written
        report["result"] = f"{type(e).__name__}: {e}"
        log(f"STOPPED after {report['saved']} saved line(s) -- {report['result'][:300]}")
        rc = 1
    with tempfile.TemporaryDirectory(prefix="raf_apex_entry_") as tmp:
        out = Path(tmp) / "report.json"
        out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
        RAP.seed_inc(out, REPORT, REPORT_NAME, "application/json")
    return rc


if __name__ == "__main__":
    sys.exit(main())
