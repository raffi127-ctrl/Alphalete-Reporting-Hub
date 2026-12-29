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
def _forget_page_read(base: Path, page: str) -> None:
    """Drop the kept reading of one page, so the next look really reads it.
    Without this every "look again" got the first answer back: the page that
    was called cut off once stayed cut off (12/28, one ID, five ticks)."""
    if page:
        (base / "crops" / "reads" / f"{Path(page).stem}.json").unlink(
            missing_ok=True)


def _found_for_mail(mail, owed, day: dt.date, log=print, *,
                    again: bool = False) -> Dict[str, dict]:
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
    # A REFUSED CROP IS LOOKED AT AGAIN (Megan 2026-12-14, Katy Gossett: "you
    # should retry katy's automatically"), up to ID_LOOKS times in all -- a
    # fix to the crop rules, or a model that reads it better this time, gets
    # its chance without anybody asking. Somebody simply not in the batch is
    # not: the same pages will not grow their ID.
    tries = memo.setdefault("tries", {})
    todo = [p for p in owed
            if p.name not in memo["looked_for"]
            or (p.name in memo["found"] and not memo["found"][p.name]["ok"]
                and (again or tries.get(p.name, 1) < C.ID_LOOKS))]
    if todo:
        for p in todo:
            if p.name in memo["found"]:
                _forget_page_read(base, memo["found"][p.name].get("page", ""))
        log(f"  {mail.subject}: looking for {len(todo)} people on "
            f"{len(pages)} pages")
        for f in id_vision.find_ids(pages, todo, base / "crops", log=log):
            memo["found"][f.person.name] = {
                "ok": f.ok, "path": str(f.path) if f.path else "",
                "why": f.why, "page": f.page,
                "kind": (f.card or {}).get("kind", "")}
        for p in todo:
            if p.name in memo["looked_for"]:
                tries[p.name] = tries.get(p.name, 1) + 1
            else:
                memo["looked_for"].append(p.name)
        memo_p.write_text(json.dumps(memo, indent=1))
    return {n: {**v, "looks": tries.get(n, 1)}
            for n, v in memo["found"].items() if n in {p.name for p in owed}}


def find_owed_ids(day: dt.date, mails, owed, log=print, *,
                  again: bool = False) -> Dict[str, dict]:
    """Best result per person across the day's emails (an ok crop wins)."""
    best: Dict[str, dict] = {}
    for m in mails:
        for name, r in _found_for_mail(m, owed, day, log=log,
                                       again=again).items():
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
                                            col_label="ID Uploaded",
                                            every_copy=True)
                res["obcl"] = tick.get("status")
            log(f"  {name}: {res['status']}"
                + (f" · OBCL {res['obcl']}" if res.get("obcl") else "")
                + (f" · {res.get('error')}" if res.get("error") else ""))
            out.append(res)
    return out


def ids(day: dt.date, *, live: bool, again: bool = False, log=print) -> Dict:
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
    found = find_owed_ids(day, mails, owed, log=log, again=again)
    results = upload_ids(found, live=live, log=log)
    missing = [p.name for p in owed if p.name not in found]
    refused = {n: r["why"] for n, r in found.items() if not r["ok"]}
    for n in missing:
        log(f"  {n}: no photo ID in the batch")
    asked = []
    for n, why in refused.items():
        log(f"  {n}: NOT uploaded -- {why}")
        # Recruiting is asked once Lucy is done looking, not on a first look
        # the next tick might still turn around.
        if again or _done_looking(found[n], dt.datetime.now()):
            from automations.charter_uploads import id_ask
            if id_ask.ask(n, why, found[n].get("kind", ""), day, live=live,
                          log=log):
                asked.append(n)
    return {"mails": len(mails), "owed": len(owed), "results": results,
            "missing": missing, "refused": refused, "asked": asked}


def _done_looking(r: dict, now: dt.datetime) -> bool:
    """Every look used up, or no tick left today to take another."""
    last = (dt.datetime.combine(now.date(), C.ID_CHECK_UNTIL)
            - dt.timedelta(minutes=C.ID_CHECK_EVERY_MIN))
    return r.get("looks", 1) >= C.ID_LOOKS or now >= last


def ids_again(today: dt.date, *, live: bool, log=print) -> int:
    """By hand: one more look at every refused ID in today's and yesterday's
    batches, past the ID_LOOKS cap. The 15-minute tick only works the batch on
    the day it arrives, so an ID refused that evening had no way back in."""
    bad = 0
    for day in (today - dt.timedelta(days=1), today):
        log(f"{day}:")
        res = ids(day, live=live, again=True, log=log)
        bad += sum(1 for r in res["results"]
                   if r["status"] in ("error", "not_found", "ambiguous")
                   or (r["status"] == "uploaded" and not r.get("verified")))
        # One recruiting has been asked for is theirs now, not a failure.
        bad += len(set(res.get("refused") or {}) - set(res.get("asked") or []))
    return 1 if bad else 0


# --- the Sterling report (done on Raf's ECO box) ------------------------------
def bg_owed(values) -> list:
    """Spectrum, showed, BG Status Passed, "BG Report Uploaded" not ticked."""
    from automations.charter_uploads import obcl
    return [p for p in obcl.showed(values)
            if p.bg_status.strip().lower().startswith("pass") and not p.bg_done]


def _retry_soon(answer: dict) -> bool:
    """Answers that go stale fast: not on Charter yet, or Sterling's search
    or Download failing this once (bg_queue)."""
    st = answer.get("status")
    why = str(answer.get("why") or "").lower()
    return st == "not_found" or (
        st == "error" and why.startswith(("download failed", "search failed")))


def bg_queue(day: dt.date, *, live: bool, dry_job: bool = False,
             log=print) -> Dict:
    """Hand the people owed a report to the office's computer.

    live -> a live job. Not live -> only SAYS who it would hand over, unless
    dry_job asks for a dry job on purpose (`--bg` by hand): a dry job is still
    a Sterling sign-in on Raf's box. Anyone handed over in the last
    BG_RETRY_MIN minutes is left alone."""
    from automations.charter_uploads import obcl
    _ws, values = obcl.open_week()
    owed = bg_owed(values)
    st = load_state(day)
    jobs = st.setdefault("bg_jobs", [])
    now = dt.datetime.now()
    recent = set()
    for j in jobs:
        # A DRY job never holds back a live one (12/7: the first dry run would
        # have made the live run skip all 14 as "handed over").
        if live and j.get("mode") != "live":
            continue
        age = (now - dt.datetime.fromisoformat(j["queued"])).total_seconds() / 60
        if age >= C.BG_RETRY_MIN:
            continue
        # NOT ON CHARTER YET IS NOT A 3-HOUR WAIT (Megan 2026-12-14). Abigail
        # Whirley, Claudia Appel and Isabel Medina were all handed over before
        # they were on Charter (added, created and reinstated during the day),
        # came back "not_found", and then sat out BG_RETRY_MIN with a passed
        # report and nothing uploaded. That answer goes stale the moment
        # somebody adds them, so it holds them back only BG_NOT_FOUND_RETRY_MIN.
        # A STERLING HICCUP IS NOT A 3-HOUR WAIT EITHER (same day): Isabel
        # Medina's and Claudia Appel's Download gave no file in 180 s while
        # Abigail's, in the same job, came through -- Sterling being slow,
        # not their report. A failed search or download is tried again on
        # the same short clock; any other answer (a report that is not
        # PASSED, a PDF that fails its check) keeps the full window.
        answers = (j.get("answer") or {}).get("people") or {}
        for n in j["people"]:
            if (_retry_soon(answers.get(n) or {})
                    and age >= C.BG_NOT_FOUND_RETRY_MIN):
                continue
            recent.add(n)
    todo = [p for p in owed if p.name not in recent]
    log(f"BG report owed: {len(owed)} · handed over in the last "
        f"{C.BG_RETRY_MIN} min: {len(owed) - len(todo)} · to hand over: "
        f"{len(todo)}")
    if not todo:
        return {"queued": 0}
    if not (live or dry_job):
        log("  (dry) would hand over: " + ", ".join(p.name for p in todo))
        return {"queued": 0, "would": [p.name for p in todo]}
    from automations.office_admin import relay_client as RC
    payload = {"people": [{"first": p.first, "last": p.last} for p in todo]}
    mode = "live" if live else "dry"
    jid = RC.request_job(C.BG_OFFICE, "charter_bg", payload, mode=mode)
    jobs.append({"job_id": jid, "queued": now.isoformat(timespec="seconds"),
                 "people": [p.name for p in todo], "mode": mode})
    save_state(day, st)
    log(f"  queued {jid} ({mode}) for " + ", ".join(p.name for p in todo))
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
                                         col_label="BG Report Uploaded",
                                         every_copy=True)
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


def _cohort_today(day: dt.date) -> bool:
    """Is there a chart on this week's OBCL tab dated today? The ID email only
    comes on a cohort day; any other day the 2pm text would be a false alarm."""
    from automations.charter_uploads import obcl
    from automations.shared import obcl_charts
    ws, values = obcl.open_week()
    return any(obcl_charts.chart_date(c, ws.title) == day
               for c in obcl_charts.find_charts(values, first_label="Name",
                                                last_label="Last Name"))


def _privacy(day: dt.date, now: dt.datetime, *, live: bool, log=print) -> int:
    """Once an hour: tick "Privacy Notice Signed" for each showed Spectrum rep
    whose Charter row now reads Uploaded (charter_uploads/privacy). Returns how
    many boxes it ticked."""
    st = load_state(day)
    last = st.get("privacy_at")
    if last and (now - dt.datetime.fromisoformat(last)).total_seconds() \
            < C.PRIVACY_EVERY_MIN * 60:
        return 0
    from automations.charter_uploads import privacy
    got = privacy.run(live=live, log=log)
    if live:
        st = load_state(day)
        st["privacy_at"] = now.isoformat(timespec="minutes")
        save_state(day, st)
    return sum(1 for r in got.values() if r.get("obcl") == "marked")


def _green_rule(day: dt.date, *, live: bool, log=print) -> str:
    """Once a day: this week's OBCL tab gets the ticked-box-is-green rule
    (shared/obcl_green; Megan 12/7). The team builds each week's tab by hand,
    so the rule is put back here rather than trusted to be copied over."""
    st = load_state(day)
    if st.get("green_rule_tab"):
        return "checked today"
    from automations.charter_uploads import obcl
    from automations.shared import obcl_green
    ws, values = obcl.open_week()
    res = obcl_green.ensure(ws, values, dry_run=not live, log=log)
    if live:
        st["green_rule_tab"] = ws.title
        save_state(day, st)
    return res["status"]


def watch(now: dt.datetime | None = None, *, live: bool, log=print) -> Dict:
    """The 15-minute tick (Lucy 1). Returns what it did, for the Hub.

    BG REPORTS, all day (08:00-20:00): read back Raf's box's answers, then
    hand it whoever is newly owed a report.
    IDS, from 2pm on a cohort day: no batch email yet -> text the group ONCE
    that it hasn't come in; batch in -> upload whoever is still owed (every
    tick -- cheap, the page reads are kept)."""
    from automations.charter_uploads import id_mail
    now = now or dt.datetime.now()
    day = now.date()
    did: Dict = {}
    if not (C.BG_FROM <= now.time() <= C.ID_CHECK_UNTIL):
        log("outside working hours -- nothing to do")
        return did
    did["in_hours"] = True
    try:
        did["obcl_green"] = _green_rule(day, live=live, log=log)
    except Exception as e:                                  # noqa: BLE001
        log(f"OBCL green rule: {type(e).__name__}: {str(e)[:160]}")
    try:
        got = bg_collect(day, log=log)
        did["bg_answers"] = len(got)
        did["bg_problems"] = [g["name"] for g in got
                              if g.get("status") == "error"]
        q = bg_queue(day, live=live and C.BG_UPLOAD_LIVE, log=log)
        did["bg_queued"] = q.get("queued", 0)
    except Exception as e:                                  # noqa: BLE001
        log(f"BG: {type(e).__name__}: {str(e)[:200]}")
        did["bg_error"] = f"{type(e).__name__}: {str(e)[:120]}"
    try:
        did["privacy_ticked"] = _privacy(day, now, live=live, log=log)
    except Exception as e:                                  # noqa: BLE001
        log(f"Privacy: {type(e).__name__}: {str(e)[:200]}")
    try:
        from automations.charter_uploads import id_ask, obcl
        if any((C.OUT_DIR / "asked").glob("*.json")):
            _ws, values = obcl.open_week()
            id_ask.check_off(obcl.showed(values), day, live=live, log=log)
    except Exception as e:                                  # noqa: BLE001
        log(f"ID asks: {type(e).__name__}: {str(e)[:160]}")
    if now.time() < C.ID_CHECK_FROM:
        return did
    if not _cohort_today(day):
        log("no chart dated today on the OBCL -- no ID email expected")
        return did
    st = load_state(day)
    mails = id_mail.todays(day)
    if not any(m.batch for m in mails):
        if not st.get("not_sent_texted"):
            res = not_sent_text(live=live and C.TEXT_LIVE, log=log)
            if res.get("ok") and live and C.TEXT_LIVE:
                st["not_sent_texted"] = now.isoformat(timespec="minutes")
                save_state(day, st)
                did["texted"] = True
        else:
            log("batch not in yet; group already told at "
                f"{st['not_sent_texted']}")
        return did
    if "batch_in" not in st:
        st["batch_in"] = now.isoformat(timespec="minutes")
        save_state(day, st)
    res = ids(day, live=live and C.IDS_UPLOAD_LIVE, log=log)
    did["ids_uploaded"] = sum(1 for r in res["results"]
                              if r["status"] == "uploaded")
    did["id_problems"] = [r["name"] for r in res["results"]
                          if r["status"] in ("error", "not_found", "ambiguous")
                          or (r["status"] == "uploaded" and not r.get("verified"))]
    return did


# --- proof of delivery -----------------------------------------------------------
def still_owed(values, day: dt.date | None = None) -> List[str]:
    """What is not on Charter yet, off the week's OBCL: every showed Spectrum
    rep without "ID Uploaded", every one whose BG passed without "BG Report
    Uploaded". A box is only ever ticked once OwnerVille shows the file, so an
    empty list means it is all really there -- or, for a refused ID, that
    recruiting has been asked for a new one (id_ask.py): that post is where it
    is followed, so it doesn't hold Megan and Eve's alert open."""
    from automations.charter_uploads import id_ask, obcl
    day = day or dt.date.today()
    out = [f"{p.name}: ID" for p in obcl.showed(values)
           if not p.id_done and not id_ask.asked(p.name, day)]
    out += [f"{p.name}: BG report" for p in bg_owed(values)]
    return out


def record_delivery(did: Dict, *, values=None, log=print) -> bool:
    """Today's run manifest -- the proof shared/delivery_check reads -- written
    only when this tick hit no problem AND nothing is still owed. That is what
    lets a red alert close itself on the next clean tick. Until 2026-12-08 there
    was no proof at all: the 12/7 alert sat open a day after every ID and
    report was on Charter, waiting for someone to check by hand.

    Anything still owed takes back an earlier proof from today, so a later
    failure is never closed by a morning that was caught up. Never raises."""
    from automations.shared import run_manifest
    bad = did.get("id_problems") or did.get("bg_problems") or did.get("bg_error")
    try:
        if values is None:
            from automations.charter_uploads import obcl
            _ws, values = obcl.open_week()
        owed = still_owed(values)
    except Exception as e:                                  # noqa: BLE001
        log(f"delivery check: {type(e).__name__}: {str(e)[:160]}")
        return False
    if bad or owed:
        try:
            run_manifest._path(REPORT_ID).unlink()
        except FileNotFoundError:
            pass
        except Exception:                                   # noqa: BLE001
            pass
        if owed:
            log(f"not all on Charter yet ({len(owed)}): " + ", ".join(owed[:6]))
        return False
    try:
        run_manifest.write_manifest(
            REPORT_ID, succeeded=["IDs", "BG reports"],
            note="every showed Spectrum rep's ID and passed BG report is on "
                 "Charter, or recruiting has been asked for a new ID")
    except Exception as e:                                  # noqa: BLE001
        log(f"delivery check: couldn't write the manifest ({type(e).__name__})")
        return False
    log("nothing left for Lucy to upload -- delivery recorded")
    return True


def _alert_open() -> bool:
    """Has this job a red alert still open? (hub_publish keeps a marker until
    a clean publish closes it.)"""
    try:
        from automations.day_orchestrator.hub_publish import _fail_marker
        return _fail_marker(REPORT_ID).exists()
    except Exception:                                       # noqa: BLE001
        return False


# --- the Hub card --------------------------------------------------------------
HUB_EVERY_SECONDS = 3600
REPORT_ID, REPORT_NAME = "charter_uploads", "Charter Uploads (IDs + BG reports)"


def _hub(did: Dict, live: bool) -> None:
    """A row on the Hub card only when a tick DID something (a 15-minute
    poller would bury the log), green at most once an hour, red at once.
    Published from a detached child so a slow Sheet never holds a tick."""
    try:
        from automations.shared import hub_autopublish
        hub_autopublish.nothing_to_report()
    except Exception:                                       # noqa: BLE001
        pass
    if not live:
        return
    acted = did.get("ids_uploaded") or did.get("bg_queued") or \
        did.get("bg_answers") or did.get("texted") or did.get("privacy_ticked")
    bad = did.get("id_problems") or did.get("bg_problems") or did.get("bg_error")
    # All on Charter while a red alert is open: a green row is what closes it
    # (hub_publish asks delivery_check, which reads record_delivery's proof).
    closes = did.get("delivered") and _alert_open()
    if not (acted or bad or closes):
        return
    status = "failed" if bad else "success"
    try:
        import subprocess
        import time
        st_p = C.OUT_DIR / "hub.json"
        st = json.loads(st_p.read_text()) if st_p.exists() else {}
        if status == "success" and time.time() - st.get("at", 0) < HUB_EVERY_SECONDS:
            return
        st_p.parent.mkdir(parents=True, exist_ok=True)
        st_p.write_text(json.dumps({"at": time.time()}))
        subprocess.Popen(
            [sys.executable, "-m", "automations.charter_uploads.run",
             "--hub-publish", status],
            cwd=str(C.REPO), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True)
    except Exception:                                       # noqa: BLE001
        pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="automations.charter_uploads.run")
    ap.add_argument("--ids", action="store_true",
                    help="one Government ID pass for today")
    ap.add_argument("--ids-again", action="store_true",
                    help="one more look at the refused IDs in today's and "
                         "yesterday's batches")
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
    ap.add_argument("--hub-publish", default=None, choices=("success", "failed"),
                    help=argparse.SUPPRESS)       # the detached Hub child
    args = ap.parse_args(argv)
    if args.hub_publish:
        from automations.day_orchestrator.hub_publish import publish_done
        publish_done(REPORT_ID, REPORT_NAME, args.hub_publish)
        return 0
    day = dt.date.fromisoformat(args.day) if args.day else dt.date.today()
    if args.watch:
        did = watch(live=args.live)
        if args.live and did.get("in_hours"):
            did["delivered"] = record_delivery(did)
        _hub(did, args.live)
        print(f"tick: {did}")
        return 0
    if args.ids_again:
        return ids_again(day, live=args.live)
    if args.bg:
        bg_queue(day, live=args.live, dry_job=not args.live)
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
