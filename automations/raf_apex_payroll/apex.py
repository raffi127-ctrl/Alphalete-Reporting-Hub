"""Lucy's browser on Raf's Apex (Alphalete Marketing Inc., corp 109136),
signed in with Maud's own Apex user (no 2-step code -- Maud 2026-12-03).

Reading uses the lock in "block" mode (apex_guard): only reads + the sign-in
form leave the browser. Writing uses "payroll-entries": the same, plus ONE
kind of change -- saving one rep's line on a pay period (PUT
payrolls/<id>/entries/<PayPeriodID>), exactly what Apex's "Save & Recalculate"
sends. Submit Payroll (PUT payrolls/<id>/locked/true) can never leave.
Sign-in: user name + password only (raf_admin_pay.pull.sign_in); one try per
run, and after two misses in a row Lucy stops so the account never locks.
"""
from __future__ import annotations

import contextlib
import datetime as dt
from typing import Iterator, List, Tuple

KEY = "payroll"
API = "https://apexapi.herbjoyent.com/"


class ApexError(RuntimeError):
    pass


GET_JS = """async ([api, path, auth]) => {
  for (let t = 0; t < 3; t++) {
    const r = await fetch(api + path, {headers: {Authorization: auth}});
    if (r.ok) return {ok: true, data: await r.json()};
    if (r.status === 401 || r.status === 403) return {ok: false, status: r.status};
    await new Promise(s => setTimeout(s, 1500));
  }
  return {ok: false, status: 'retry'};
}"""

PUT_JS = """async ([api, path, auth, body]) => {
  try {
    const r = await fetch(api + path, {method: 'PUT',
      headers: {Authorization: auth, 'Content-Type': 'application/json'},
      body: JSON.stringify(body)});
    return {ok: r.ok, status: r.status};
  } catch (e) { return {ok: false, status: String(e).slice(0, 80)}; }
}"""


class Apex:
    def __init__(self, page, auth: str):
        self.page, self.auth = page, auth

    def get(self, path: str):
        d = self.page.evaluate(GET_JS, [API, path, self.auth])
        if not d.get("ok"):
            raise ApexError(f"GET {path.split('?')[0]} failed ({d.get('status')})")
        return d["data"]

    def period(self, corp: int, week_end: dt.date) -> dict:
        """The pay period that ends on this Sunday (PayrollID, Locked, ...)."""
        rows = self.get(f"payrolls/icd-corporation/{corp}")
        hit = [p for p in rows if str(p.get("EndDate", ""))[:10] == week_end.isoformat()]
        if not hit:
            raise ApexError(f"Apex has no pay period ending {week_end:%m/%d/%Y} yet")
        return hit[0]

    def payroll(self, payroll_id: int) -> dict:
        return self.get(f"payrolls/{payroll_id}")

    def save_entry(self, payroll_id: int, body: dict) -> Tuple[bool, str]:
        d = self.page.evaluate(PUT_JS, [API, f"payrolls/{payroll_id}/entries/{body['PayPeriodID']}",
                                        self.auth, body])
        return bool(d.get("ok")), str(d.get("status"))


@contextlib.contextmanager
def session(write: bool = False, headless: bool = True, log=print, key: str = KEY) -> Iterator[Apex]:
    from patchright.sync_api import sync_playwright
    from automations.icd_alerts import apex_guard as G
    from automations.icd_alerts import apex_login as L
    from automations.icd_alerts import apex_signin as AS
    from automations.raf_admin_pay import pull as P
    from automations.raf_admin_pay.accounts import ALL_ACCOUNTS, load_login, use_account

    acct = ALL_ACCOUNTS[key]
    with use_account(key):
        login = load_login(key)
        if not login:
            raise ApexError("no saved Apex login on this machine -- run "
                            f"`python -m automations.raf_admin_pay.setup {key}` on Maud's Mac")
        AS.APEX_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                str(AS.APEX_PROFILE_DIR), headless=headless,
                args=["--disable-sync"], **G.launch_args())
            # the lock goes on before Apex opens
            guard = G.install(ctx, "payroll-entries" if write else "block")
            try:
                box = P.watch_token(ctx)
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                try:
                    auth = P._open_app(page, box)
                except SystemExit:
                    if L.stopped():
                        raise ApexError(f"Lucy's sign-in is stopped after {L.MAX_FAILS} failed "
                                        "tries -- re-run the setup")
                    ok, step = P.sign_in(page, login, log=log)
                    if not ok:
                        raise ApexError(f"sign-in {step}")
                    log("signed in to Apex by herself")
                    auth = P._open_app(page, box)
                if not P.sees_corp(page, acct["corp"], auth):
                    raise ApexError(f"this Apex login does not see {acct['name']} ({acct['corp']})")
                yield Apex(page, auth)
            finally:
                guard.save()
                ctx.close()


def sales_entries(payroll: dict) -> List[dict]:
    return list(payroll.get("SalesPayrollEntries") or [])
