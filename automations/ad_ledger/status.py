"""Reopen a closed Indeed posting -- flip its status from Closed to Open.

WHY (Carlos 2026-11-29). Every ad was closed on 11/25 for billing; with the
accounts paid he wants the best ones back on: "open up the account that
they're in and change the status of the ad to opened". His words for how:
"you'll be on the All Jobs page ... go to the closed ad ... and just switch
the status from closed to open. It's not going to ask you to confirm the
daily budget or anything."

WHAT IT DOES. For each ledger key given (title|zip|posted|account -- column A
of 'Ad Ledger'): opens the account's Octo profile, loads the jobs list with
closed jobs showing, finds the posting by Indeed's own id, and picks "Open"
in its status dropdown. Then it reloads and reads the status back.

  python -m automations.ad_ledger.status --key "<ledger key>" [--key ...]          # look only
  python -m automations.ad_ledger.status --key "<ledger key>" [--key ...] --live   # change it

WITHOUT --live it changes nothing: it opens the dropdown, lists the choices,
and closes it again.

IT STOPS RATHER THAN GUESS. If Indeed answers the click with a NEW dialog (a
budget, a plan, a payment form, a confirmation it has not seen), it reads the
dialog's text into the result, presses Escape, and leaves that posting for a
person. If Indeed sends the click to its "Sponsor job" page instead (seen
2026-11-30 on a Premium ad: "This job must be sponsored because it's too
similar to a recent job" -- pick a plan or a custom budget, then Save), it
saves nothing there and reports the posting as waiting on its budget page.
Indeed's own "Help us improve" survey prompt sits on the jobs list from the
moment it loads; it is not an answer to the click and is ignored (11/30 it
made a posting that HAD reopened read as "Indeed asked something"). It never types a budget or payment detail, never clicks a verify
wall, never touches a posting it was not given, and a posting that is already
Open is left alone (so running it twice is harmless).
"""
from __future__ import annotations  # the office machines run Python 3.9

import argparse
import datetime as dt
import json
import sys
import time
from typing import Dict, List, Optional

from automations.ad_ledger import indeed, store
from automations.oat_processing import octo_lookup as O

COMBO = '[data-testid="top-level-job-status"]'
MARK = "data-ledger-target"
MARK_JS = r"""(id) => {
  document.querySelectorAll('[%s]').forEach(e => e.removeAttribute('%s'));
  for (const tr of document.querySelectorAll('tr')) {
    const a = tr.querySelector('a[href*="employerJobId"]');
    if (!a) continue;
    let got = '';
    try { got = new URL(a.href).searchParams.get('employerJobId') || ''; } catch (e) {}
    if (got === id) {
      const c = tr.querySelector('[data-testid="top-level-job-status"]');
      tr.setAttribute('%s', '1');
      return {found: true, status: c ? (c.innerText || '').replace(/\s+/g, ' ').trim() : '',
              row: (tr.innerText || '').replace(/\s+/g, ' ').slice(0, 140)};
    }
  }
  return {found: false};
}""" % (MARK, MARK, MARK)
DIALOG_JS = r"""() => [...document.querySelectorAll('[role=dialog],[aria-modal=true]')]
  .filter(d => d.offsetParent !== null || d.getClientRects().length)
  .map(d => (d.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 400)).filter(t => t)"""


SURVEYS = ("help us improve",)   # Indeed's feedback prompt -- on the page before any click


def new_questions(before: List[str], after: List[str]) -> List[str]:
    """Dialogs that appeared because of the click: not there before, and not a survey prompt."""
    seen = set(before)
    return [d for d in after if d not in seen and d.strip().lower() not in SURVEYS]


def _log(msg: str) -> None:
    print("%s  %s" % (dt.datetime.now().strftime("%m-%d %H:%M:%S"), msg), flush=True)


def targets(st: Dict, keys: List[str]) -> Dict[str, List[Dict]]:
    """{account: [posting, ...]} for the ledger keys asked for (unknown keys raise)."""
    by_key = {store.key_of(p): dict(p, id=jid) for jid, p in st["postings"].items() if store.ran(p)}
    out: Dict[str, List[Dict]] = {}
    for k in keys:
        if k not in by_key:
            raise SystemExit("no posting on the ledger with key %r" % k)
        out.setdefault(by_key[k]["account"], []).append(by_key[k])
    return out


def _wait_list(page) -> str:
    deadline = time.time() + indeed.LIST_WAIT_S
    while time.time() < deadline:
        page.wait_for_timeout(3000)
        if indeed.signed_out(page):
            return "signed out"
        if O.walled(page):
            if not O.wait_clear(page, _log):
                return "verify wall (waited, never clicked)"
            continue
        if page.locator(COMBO).count():
            page.wait_for_timeout(2500)
            return "ok"
    return "jobs list never loaded"


def reopen_one(page, post: Dict, live: bool) -> Dict:
    res = {"title": post.get("title"), "zip": post.get("zip"), "posted": post.get("posted")}
    got = page.evaluate(MARK_JS, post["id"])
    if not got.get("found"):
        res["result"] = "not found on the first page of the jobs list"
        return res
    res["was"] = got.get("status")
    if got.get("status") == "Open":
        res["result"] = "already open"
        return res
    combo = page.locator("[%s] %s" % (MARK, COMBO)).first
    combo.scroll_into_view_if_needed(timeout=10000)
    before = page.evaluate(DIALOG_JS)
    combo.click(timeout=15000)
    page.wait_for_timeout(1500)
    # EVERY row's menu is in the page at once (2026-11-29: 43 options on a
    # 16-job list), so "the first Open" is some other ad's. Only the menu that
    # just opened is visible: read and click inside that one alone.
    shown = page.locator("[role=option]:visible")
    opts = [t.strip() for t in shown.all_inner_texts() if t.strip()]
    res["choices"] = opts
    if len(opts) > 4 or "Open" not in opts:
        page.keyboard.press("Escape")
        res["result"] = ("more than one status menu is showing -- left alone" if len(opts) > 4
                         else "no 'Open' choice in its status menu")
        return res
    if not live:
        page.keyboard.press("Escape")
        res["result"] = "dry run: would pick Open"
        return res
    shown.get_by_text("Open", exact=True).first.click(timeout=10000)
    page.wait_for_timeout(4000)
    if "/sponsor/" in page.url:
        res["result"] = "Indeed opened its budget page (Sponsor job) -- nothing saved, left for a person"
        return res
    dialogs = new_questions(before, page.evaluate(DIALOG_JS))
    if dialogs:
        res["dialog"] = dialogs[0]
        page.keyboard.press("Escape")
        page.wait_for_timeout(1500)
        res["result"] = "Indeed asked something -- left for a person"
        return res
    res["result"] = "picked Open"
    return res


def run(keys: List[str], live: bool, office_id: str = "11580") -> int:
    st = store.load(office_id)
    want = targets(st, keys)
    profs = {store.account_name(x["title"]): x for x in O.profiles(office_id)}
    waited = 0
    while O._lock_held():
        if waited >= 40:
            _log("another Octo run still holds its lock after 40 min -- not starting")
            return 3
        time.sleep(60)
        waited += 1
    ok, why, _ = O.ensure_octo(_log)
    if not ok:
        _log("Octo: " + why)
        return 2
    out: List[Dict] = []
    guard = O._focus_guard()
    O._write_lock()
    try:
        with O._sync_playwright()() as p:
            for account, posts in want.items():
                prof = profs.get(account)
                if not prof:
                    out += [{"account": account, "title": x.get("title"), "result": "no Octo profile for this account"} for x in posts]
                    continue
                ws = O.octo_start(prof["uuid"], _log)
                if not ws:
                    out += [{"account": account, "title": x.get("title"), "result": "skipped: " + O.last_start_error()} for x in posts]
                    continue
                page = None
                browser = None
                try:
                    browser = p.chromium.connect_over_cdp(ws, timeout=60000)
                    page = browser.contexts[0].new_page()
                    page.set_viewport_size({"width": 1600, "height": 1200})
                    for post in posts:
                        page.goto(indeed.JOBS_URL, wait_until="domcontentloaded", timeout=90000)
                        state = _wait_list(page)
                        if state != "ok":
                            out.append({"account": account, "title": post.get("title"), "result": state})
                            continue
                        res = dict(reopen_one(page, post, live), account=account)
                        if res.get("result") == "picked Open":      # read it back off a fresh load
                            page.goto(indeed.JOBS_URL, wait_until="domcontentloaded", timeout=90000)
                            if _wait_list(page) == "ok":
                                now = page.evaluate(MARK_JS, post["id"])
                                res["now"] = now.get("status") if now.get("found") else "not found after reload"
                                res["result"] = "REOPENED" if res["now"] == "Open" else "picked Open, but it reads %r" % res["now"]
                        out.append(res)
                except Exception as e:  # noqa: BLE001
                    out.append({"account": account, "result": "error: " + str(e).split("\n")[0][:160]})
                finally:
                    try:
                        if page:
                            page.close()
                    except Exception:  # noqa: BLE001
                        pass
                    O.octo_close(prof["uuid"], browser, _log)   # quits by itself, as a person's close does
                time.sleep(2)
    finally:
        O._clear_lock()
        try:
            if guard:
                guard.stop()
        except Exception:  # noqa: BLE001
            pass
    for r in out:
        _log("%-28s %-44s %s%s" % (r.get("account", "")[:28], str(r.get("title"))[:44], r.get("result"),
                                   ("  | dialog: " + r["dialog"][:160]) if r.get("dialog") else ""))
    print("RESULT " + json.dumps(out), flush=True)
    bad = [r for r in out if r.get("result") not in ("REOPENED", "already open", "dry run: would pick Open")]
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--key", action="append", required=True, help="a ledger key (column A of 'Ad Ledger'); repeatable")
    ap.add_argument("--live", action="store_true", help="actually pick Open (without it nothing changes)")
    ap.add_argument("--office", default="11580")
    a = ap.parse_args(argv)
    return run(a.key, a.live, a.office)


if __name__ == "__main__":
    sys.exit(main())
