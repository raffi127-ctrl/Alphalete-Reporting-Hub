"""Read every pay period's Office Admin lines from one of Raf's Apex accounts.

READ-ONLY, under Lucy's Apex lock (icd_alerts.apex_guard "block": only reads
plus the sign-in forms leave the browser). Headless, in this account's own
browser profile; signs in by herself with the saved user name + password
(accounts.py) when the session is gone -- one try per run, and after two
misses in a row she stops (apex_login's fail count) so the account never
gets locked.

PASSWORD ONLY, ON PURPOSE (Maud 2026-12-01: "Do not add the authentication").
apex_login.sign_in is NOT used: on a 2-step screen it presses "Use
Authenticator". sign_in() below presses nothing but the sign-in button; if
Apex ever asks for a code or a 2-step choice it STOPS and says so.

The page's own API token is picked up from its XHR (an init script hooks
setRequestHeader), then plain GETs to apexapi.herbjoyent.com:
    corporations/module/Payroll        -> which company this login sees (checked)
    payrolls/icd-corporation/<corp>    -> every pay period
    payrolls/<PayrollID>               -> OfficeAdminPayrollEntries + totals
Output: the TSV shape build.py reads (#ACCT/#PER/#ROSTER/#HDR/#ROWS). Nothing
is printed but counts.
"""
from __future__ import annotations

import re
import time

from automations.raf_admin_pay.accounts import ACCOUNTS, load_login, use_account

API = "https://apexapi.herbjoyent.com/"
FIELDS = ["Department", "BasisOfPay", "Salary", "Bonus", "DiscretionaryBonus",
          "CommissionBonus", "VolumeBonus", "TotalCommission", "RegularHours",
          "RegularAmount", "OvertimeAmount", "TravelAllowance", "CellAllowance",
          "SickPayAmount", "TrainingPay", "HolidayPay", "GrossPay",
          "NetPayAddition", "NetPayDeduction", "Comments", "EmployeeStatusID",
          "EmployeeID"]

HOOK_JS = """(() => {
  if (window.__rafHooked) return; window.__rafHooked = 1;
  const o = XMLHttpRequest.prototype.setRequestHeader;
  XMLHttpRequest.prototype.setRequestHeader = function (k, v) {
    if (/authorization/i.test(k) && v) window.__rafAuth = v;
    return o.apply(this, arguments);
  };
})();"""

# Every period, 4 at a time. Returns plain data; Python writes the TSV.
PULL_JS = """async ([api, corp, F]) => {
  const auth = window.__rafAuth;
  const get = async p => {
    for (let t = 0; t < 3; t++) {
      const r = await fetch(api + p, {headers: {Authorization: auth}});
      if (r.ok) return r.json();
      if (r.status === 401 || r.status === 403) return {__status: r.status};
      await new Promise(s => setTimeout(s, 1500));
    }
    return {__status: 'retry'};
  };
  const corps = await get('corporations/module/Payroll');
  if (corps.__status) return {error: 'corporations ' + corps.__status};
  const ids = (corps || []).map(c => c.Id);
  if (!ids.includes(corp)) return {error: 'wrong account', seen: ids};
  const list = await get('payrolls/icd-corporation/' + corp);
  if (list.__status || !Array.isArray(list)) return {error: 'period list ' + list.__status};
  const per = [], rows = [], errs = [];
  let i = 0;
  const work = async () => {
    while (i < list.length) {
      const p = list[i++];
      const d = await get('payrolls/' + p.PayrollID);
      if (d.__status) { errs.push(p.PayrollID); continue; }
      const end = p.EndDate.slice(0, 10);
      const ents = d.OfficeAdminPayrollEntries || [];
      per.push([p.StartDate.slice(0, 10), end, !!p.Complete, d.OfficeAdminPayrollTotal,
                d.OwnerPayrollTotal, d.CompanyPayrollTotal, ents.length]);
      for (const e of ents) {
        if (!(e.GrossPay || e.NetPayAddition || e.NetPayDeduction)) continue;
        rows.push([end, e.EmployeeFirstName, e.EmployeeLastName, ...F.map(k => e[k])]);
      }
    }
  };
  await Promise.all([work(), work(), work(), work()]);
  return {acct: (list[0] || {}).ClientName, per, rows, errs, n: list.length};
}"""


class PullError(RuntimeError):
    pass


def _cell(v) -> str:
    if v is None:
        return ""
    if v is True or v is False:
        return "true" if v else "false"
    return str(v).replace("\t", " ").replace("\n", " ").replace("\r", " ")


def to_tsv(d: dict) -> str:
    per = sorted(d["per"], key=lambda r: r[1])
    out = ["#ACCT\t" + _cell(d["acct"]), "#PER"]
    out += ["\t".join(_cell(x) for x in r) for r in per]
    out += ["#HDR\t" + "\t".join(["End", "First", "Last"] + FIELDS), "#ROWS"]
    out += ["\t".join(_cell(x) for x in r)
            for r in sorted(d["rows"], key=lambda r: (r[0], r[1] or "", r[2] or ""))]
    return "\n".join(out) + "\n"


def latest_complete(d: dict) -> str:
    """Newest period end Apex marks Complete ('' if none)."""
    ends = [r[1] for r in d["per"] if r[2]]
    return max(ends) if ends else ""


def _to_payroll(page) -> None:
    """Payroll Entry by the in-app link (pnl.to_payroll's route); a login form
    raises SystemExit (carlos_payroll_pull's 'session expired')."""
    from automations.carlos_payroll_pull import run as AP
    try:
        AP.goto_payroll_entry(page)
        return
    except RuntimeError:
        pass
    AP._dismiss_modal(page)
    page.goto(AP.APEX_URL.rstrip("/") + "/payrolls", wait_until="domcontentloaded")
    for _ in range(40):
        AP._dismiss_modal(page)
        if AP.period_on_page(page):
            return
        time.sleep(1)
    raise RuntimeError("Payroll Entry did not load")


_CODE_OR_2STEP = re.compile(r"verification code|authenticator|two-factor|2fa option|"
                           r"select verification method|security code", re.I)


def sign_in(page, login: dict, log=print):
    """User name + password, nothing else. (ok, step). One try; counts misses
    in this account's own state file (accounts.use_account must be active)."""
    from automations.carlos_payroll_pull import run as AP
    from automations.icd_alerts import apex_login as L
    step = "open"
    try:
        page.goto(AP.APEX_URL, wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(4000)
        if L._past_login(page):
            return True, "already signed in"
        step = "user name box"
        user = page.locator(L._USER).first
        user.wait_for(state="visible", timeout=30_000)
        user.fill(login["username"])
        step = "password box"
        pw = page.locator(L._PASS).first
        if not pw.count() or not pw.is_visible():
            L._submit(page, user)
            pw.wait_for(state="visible", timeout=30_000)
        pw.fill(login["password"])
        page.wait_for_timeout(L.PRE_SUBMIT_WAIT_S * 1000)   # Cloudflare clears itself
        L._submit(page, pw)
        step = "after password"
        for _ in range(30):
            page.wait_for_timeout(2000)
            if L._past_login(page):
                break
            body = page.inner_text("body", timeout=5000) or ""
            if page.locator(L._CODE).count() or _CODE_OR_2STEP.search(body):
                # Apex's "set up multi-factor" reminder can flash up on a good
                # sign-in too -- give the menu a moment before calling it a stop.
                page.wait_for_timeout(5000)
                if L._past_login(page):
                    break
                step = "Apex asked for a 2-step code (not set up on purpose -- nothing pressed)"
                break
        ok = L._past_login(page)
    except Exception as e:  # noqa: BLE001
        log(f"apex sign-in stopped at {step} ({type(e).__name__})")
        ok = False
    if not ok and "2-step" not in step:
        step = f"{step} [{L.where(page)}]"
    L._record(ok, step)
    return ok, ("signed in" if ok else "failed at " + step)


def _auth(page) -> str:
    """The page's API token; nudges the SPA (another in-app link and back) if
    it has not sent an API call yet."""
    for attempt in range(3):
        for _ in range(10):
            a = page.evaluate("() => window.__rafAuth || ''")
            if a:
                return a
            time.sleep(1)
        page.evaluate("""() => { const a = document.querySelector('a[href="/payroll-invoices"]')
                                 || document.querySelector('a[href="/payroll/grosspayhistory"]');
                                 a && a.click(); }""")
        time.sleep(4)
        page.evaluate("""() => { const a = document.querySelector('a[href="/payrolls"]'); a && a.click(); }""")
        time.sleep(4)
    raise PullError("the Apex page never sent its API token")


def pull(key: str, log=print, headless: bool = True) -> dict:
    """{acct, per, rows, errs, n} for this account. Raises PullError."""
    from patchright.sync_api import sync_playwright
    from automations.icd_alerts import apex_guard as G
    from automations.icd_alerts import apex_login as L
    from automations.icd_alerts import apex_signin as AS

    corp, name = ACCOUNTS[key]["corp"], ACCOUNTS[key]["name"]
    with use_account(key):
        login = load_login(key)
        if not login:
            raise PullError(f"{name}: no saved login on this machine -- run "
                            f"`python -m automations.raf_admin_pay.setup {key}` on Maud's Mac")
        AS.APEX_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                str(AS.APEX_PROFILE_DIR), headless=headless,
                args=["--disable-sync"], **G.launch_args())
            guard = G.install(ctx, "block")      # the lock goes on before Apex opens
            try:
                ctx.add_init_script(HOOK_JS)
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                try:
                    _to_payroll(page)
                except SystemExit:
                    if L.stopped():
                        raise PullError(f"{name}: Lucy's own sign-in is stopped after "
                                        f"{L.MAX_FAILS} failed tries -- re-run the setup")
                    ok, step = sign_in(page, login, log=log)
                    if not ok:
                        raise PullError(f"{name}: sign-in {step}")
                    log(f"{name}: signed in by herself")
                    _to_payroll(page)
                _auth(page)
                d = page.evaluate(PULL_JS, [API, corp, FIELDS])
            finally:
                guard.save()
                ctx.close()
    if d.get("error"):
        raise PullError(f"{name}: {d['error']}" + (f" (sees {d.get('seen')})" if d.get("seen") else ""))
    if d["errs"]:
        raise PullError(f"{name}: {len(d['errs'])} of {d['n']} pay periods would not load")
    log(f"{name}: {d['n']} pay periods, {len(d['rows'])} admin lines, "
        f"newest complete WE {latest_complete(d) or '-'}")
    return d
