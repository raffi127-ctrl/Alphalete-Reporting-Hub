"""Charter uploads: Government ID (and the Sterling report, see bg.py).

    # what would happen today, nothing touched:
    python -m automations.charter_uploads.run --ids
    # do it:
    python -m automations.charter_uploads.run --ids --live
    # the scheduled tick (2pm, then every 15 min until the batch is in):
    python -m automations.charter_uploads.run --watch [--live]

Who: every Spectrum person on this week's OBCL tab who SHOWED and whose
"ID Uploaded" box is not ticked yet (obcl.py).
What: their photo ID out of the day's batch (id_mail -> camscanner ->
id_vision), cropped and checked twice, onto Charter's Government ID row
(ov_docs), then the OBCL box ticked -- only after OwnerVille shows it.

Nothing is guessed. A person whose ID is not in the batch, or whose crop fails
the second look, is LISTED, never uploaded with something close.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Dict, List

from automations.charter_uploads import config as C


# --- per-day state ------------------------------------------------------------
def _state_path(day: dt.date) -> Path:
    return C.day_dir(day) / "state.json"


def load_state(day: dt.date) -> Dict:
    p = _state_path(day)
    return json.loads(p.read_text()) if p.exists() else {}


def save_state(day: dt.date, st: Dict) -> None:
    p = _state_path(day)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(st, indent=1, default=str))


# --- finding the IDs ----------------------------------------------------------
def _found_for_mail(mail, owed, day: dt.date, log=print) -> Dict[str, dict]:
    """{name: {ok, path, why, page}} for the owed people, off one email.

    Kept in found.json next to the pages: a later tick only looks again for
    people it has not looked for yet (a late add to the OBCL)."""
    from automations.charter_uploads import camscanner, id_vision
    base = C.day_dir(day) / mail.key
    pages_dir = base / "pages"
    pages = sorted(pages_dir.glob("page-*.jpg"))
    if not pages:
        log(f"  {mail.subject}: saving the pages")
        pages = camscanner.save_pages(mail.link, pages_dir, log=log)
    memo_p = base / "found.json"
    memo = json.loads(memo_p.read_text()) if memo_p.exists() else {
        "looked_for": [], "found": {}}
    todo = [p for p in owed if p.name not in memo["looked_for"]]
    if todo:
        log(f"  {mail.subject}: looking for {len(todo)} people on "
            f"{len(pages)} pages")
        for f in id_vision.find_ids(pages, todo, base / "crops", log=log):
            memo["found"][f.person.name] = {
                "ok": f.ok, "path": str(f.path) if f.path else "",
                "why": f.why, "page": f.page}
        memo["looked_for"] += [p.name for p in todo]
        memo_p.write_text(json.dumps(memo, indent=1))
    return {n: v for n, v in memo["found"].items()
            if n in {p.name for p in owed}}


def find_owed_ids(day: dt.date, mails, owed, log=print) -> Dict[str, dict]:
    """Best result per person across the day's emails (an ok crop wins)."""
    best: Dict[str, dict] = {}
    for m in mails:
        for name, r in _found_for_mail(m, owed, day, log=log).items():
            if name not in best or (r["ok"] and not best[name]["ok"]):
                best[name] = r
    return best


# --- uploading ----------------------------------------------------------------
def upload_ids(found: Dict[str, dict], *, live: bool, log=print) -> List[dict]:
    """Upload every ok crop to its person's Charter Government ID row, and
    tick the OBCL box for each one OwnerVille now shows (or already showed)."""
    from automations.charter_uploads import ov_docs
    from automations.digi_docs import ownerville as ov
    from automations.headshots import sheet_log
    todo = {n: r for n, r in found.items() if r["ok"]}
    out = []
    if not todo:
        return out
    with ov.session(headless=True) as page:
        for name, r in sorted(todo.items()):
            try:
                res = ov_docs.upload_on_page(page, name, Path(r["path"]),
                                             C.ROW_GOV_ID, dry_run=not live)
            except Exception as e:                          # noqa: BLE001
                res = {"status": "error", "name": name,
                       "error": f"{type(e).__name__}: {str(e)[:160]}"}
            on_file = (res["status"] == "already_on_file"
                       or (res["status"] == "uploaded" and res.get("verified")))
            if on_file:
                tick = sheet_log.log_upload(name, dry_run=not live,
                                            verbose=False,
                                            col_label="ID Uploaded")
                res["obcl"] = tick.get("status")
            log(f"  {name}: {res['status']}"
                + (f" · OBCL {res['obcl']}" if res.get("obcl") else "")
                + (f" · {res.get('error')}" if res.get("error") else ""))
            out.append(res)
    return out


def ids(day: dt.date, *, live: bool, log=print) -> Dict:
    """One pass: today's emails -> owed people -> crops -> uploads."""
    from automations.charter_uploads import id_mail, obcl
    mails = id_mail.todays(day)
    _ws, values = obcl.open_week()
    showed = obcl.showed(values)
    owed = [p for p in showed if not p.id_done]
    log(f"ID email(s) today: {len(mails)} · Spectrum showed: {len(showed)} · "
        f"still owed an ID: {len(owed)}")
    if not mails or not owed:
        return {"mails": len(mails), "owed": len(owed), "results": []}
    found = find_owed_ids(day, mails, owed, log=log)
    results = upload_ids(found, live=live, log=log)
    missing = [p.name for p in owed if p.name not in found]
    refused = {n: r["why"] for n, r in found.items() if not r["ok"]}
    for n in missing:
        log(f"  {n}: no photo ID in the batch")
    for n, why in refused.items():
        log(f"  {n}: NOT uploaded -- {why}")
    return {"mails": len(mails), "owed": len(owed), "results": results,
            "missing": missing, "refused": refused}


# --- the Sterling report (done on Raf's ECO box) ------------------------------
def bg_owed(values) -> list:
    """Spectrum, showed, BG Status Passed, "BG Report Uploaded" not ticked."""
    from automations.charter_uploads import obcl
    return [p for p in obcl.showed(values)
            if p.bg_status.strip().lower().startswith("pass") and not p.bg_done]


def bg_queue(day: dt.date, *, live: bool, log=print) -> Dict:
    """Hand the people owed a report to the office's computer, once each.
    A person already in an unanswered job (younger than BG_JOB_STALE_MIN) is
    not sent again."""
    from automations.charter_uploads import obcl
    from automations.office_admin import relay_client as RC
    _ws, values = obcl.open_week()
    owed = bg_owed(values)
    st = load_state(day)
    jobs = st.setdefault("bg_jobs", [])
    now = dt.datetime.now()
    busy = set()
    for j in jobs:
        age = (now - dt.datetime.fromisoformat(j["queued"])).total_seconds() / 60
        if not j.get("collected") and age < C.BG_JOB_STALE_MIN:
            busy |= set(j["people"])
    todo = [p for p in owed if p.name not in busy]
    log(f"BG report owed: {len(owed)} · already with {C.BG_OFFICE}'s computer: "
        f"{len(owed) - len(todo)} · to hand over: {len(todo)}")
    if not todo:
        return {"queued": 0}
    payload = {"people": [{"first": p.first, "last": p.last} for p in todo]}
    jid = RC.request_job(C.BG_OFFICE, "charter_bg", payload,
                         mode="live" if live else "dry")
    jobs.append({"job_id": jid, "queued": now.isoformat(timespec="seconds"),
                 "people": [p.name for p in todo], "mode":
                 "live" if live else "dry"})
    save_state(day, st)
    log(f"  queued {jid} ({'live' if live else 'dry'}) for "
        + ", ".join(p.name for p in todo))
    return {"queued": len(todo), "job_id": jid}


def bg_collect(day: dt.date, *, log=print) -> List[Dict]:
    """Read back every unanswered job; tick the OBCL for each person whose
    report OwnerVille now shows. Ticks only for a LIVE job's answer."""
    from automations.headshots import sheet_log
    from automations.office_admin import relay_client as RC
    st = load_state(day)
    out = []
    for j in st.get("bg_jobs", []):
        if j.get("collected"):
            continue
        s = RC.job_status(C.BG_OFFICE, j["job_id"])
        if not s.get("answered"):
            log(f"  {j['job_id']}: {s.get('status')} -- not answered yet")
            continue
        res = s.get("result") or {}
        live = j.get("mode") == "live"
        if res.get("status") != "done":
            log(f"  {j['job_id']}: {res.get('status')} -- {res.get('error', '')}")
        for name, r in (res.get("people") or {}).items():
            on_file = (r.get("status") == "already_on_file"
                       or (r.get("status") == "uploaded" and r.get("verified")))
            if on_file and live:
                t = sheet_log.log_upload(name, verbose=False,
                                         col_label="BG Report Uploaded")
                r["obcl"] = t.get("status")
            log(f"  {name}: {r.get('status')}"
                + (f" · OBCL {r['obcl']}" if r.get("obcl") else "")
                + (f" · {r.get('why') or r.get('error')}"
                   if (r.get("why") or r.get("error")) else ""))
            out.append({"name": name, **r})
        j["collected"] = dt.datetime.now().isoformat(timespec="seconds")
        j["answer"] = res
    save_state(day, st)
    return out


# --- the 2pm watch ------------------------------------------------------------
def not_sent_text(*, live: bool, log=print) -> dict:
    from automations.b2b_dispositions import text_post as tp
    res = tp.send_to_group(C.GROUP, C.NOT_SENT_TEXT, [], dry_run=not live,
                           allow_textonly=True)
    log(f"  group text ({'sent' if live else 'dry run'}): {res.get('ok')}")
    return res


def watch(now: dt.datetime | None = None, *, live: bool, log=print) -> int:
    """The tick. Before 2pm: nothing. At/after 2pm with no batch email: text
    the group ONCE that it hasn't come in. Batch in: upload (every tick, for
    whoever is still owed -- cheap, the page reads are kept)."""
    from automations.charter_uploads import id_mail
    now = now or dt.datetime.now()
    day = now.date()
    if not (C.ID_CHECK_FROM <= now.time() <= C.ID_CHECK_UNTIL):
        log("outside the ID window -- nothing to do")
        return 0
    st = load_state(day)
    mails = id_mail.todays(day)
    if not any(m.batch for m in mails):
        if not st.get("not_sent_texted"):
            res = not_sent_text(live=live and C.TEXT_LIVE, log=log)
            if res.get("ok") and live and C.TEXT_LIVE:
                st["not_sent_texted"] = now.isoformat(timespec="minutes")
                save_state(day, st)
        else:
            log("batch not in yet; group already told at "
                f"{st['not_sent_texted']}")
        return 0
    st.setdefault("batch_in", now.isoformat(timespec="minutes"))
    save_state(day, st)
    ids(day, live=live and C.IDS_UPLOAD_LIVE, log=log)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="automations.charter_uploads.run")
    ap.add_argument("--ids", action="store_true",
                    help="one Government ID pass for today")
    ap.add_argument("--bg", action="store_true",
                    help="hand today's owed Sterling reports to Raf's ECO "
                         "computer (the charter_bg office job)")
    ap.add_argument("--bg-collect", action="store_true",
                    help="read its answers back and tick the OBCL")
    ap.add_argument("--watch", action="store_true",
                    help="the scheduled tick: 2pm on, every 15 min")
    ap.add_argument("--live", action="store_true",
                    help="actually upload / tick / text. Without it, "
                         "nothing is touched.")
    ap.add_argument("--day", default="", help="YYYY-MM-DD (default today)")
    args = ap.parse_args(argv)
    day = dt.date.fromisoformat(args.day) if args.day else dt.date.today()
    if args.watch:
        return watch(live=args.live)
    if args.bg:
        bg_queue(day, live=args.live)
        return 0
    if args.bg_collect:
        bg_collect(day)
        return 0
    if args.ids:
        res = ids(day, live=args.live)
        bad = [r for r in res["results"] if r["status"] in
               ("error", "not_found", "ambiguous")]
        return 1 if bad else 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
