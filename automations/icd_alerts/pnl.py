"""The owner's weekly PNL, done on the owner's own computer.

WHY HERE AND NOT ON A LUCY (Eve + Megan, 2026-10-29). Each Lucy Eco does its
own owner's PNL end to end, so our machines carry none of it and the payroll
never leaves the owner's Mac:

    Brought In  -- the owner's DD by rep, from Tableau, through THEIR OwnerVille
                   login (the same Tableau hop our Lucys take, p=81 SSO)
    Got Paid    -- their Apex payroll export, from Lucy's Chrome, where they
                   signed into Apex once (like the Box sign-in)
    Profit/Loss -- Brought In - Got Paid x 1.12 (payroll tax), per rep
                   (Carlos's Loom, 2026-10-26)

Nothing of it goes through the relay. The one thing that does is the DD
CHECK below, and only its count and total -- DD is a number our Lucys already
pull for every owner; the payroll is not.

STEP ONE IS THE CHECK, and it is all this file does today. Our Lucys reach the
DD with Raf's login, which sees everybody; whether an OWNER's login sees its
own rows in the same view was never tried. So on an office in PNL_KEYS this
reads the view once, files what it saw as a `probe-pnl-dd` fault (filed in the
Faults tab, never posted -- see post.notify_faults), and stops.

STEP TWO IS APEX (DD proven on Jairo's Mac 2026-10-29: $89,515.91, 49 reps,
WE 10/25, same as Lucy 3). Once the owner signs into Apex in Lucy's window
(apex_signin; autoprompt puts it up when he is at the Mac), the newest pay
period is exported to this computer and matched to the DD by rep name; the
`probe-pnl-apex` line says how many matched and who did not. The sheet comes
after that. Lucy's Apex browser runs under a lock (apex_guard): it can read,
it cannot change anything in Apex.

    python -m automations.icd_alerts.pnl --check      # run the DD check now
    python -m automations.icd_alerts.pnl --apex       # run the Apex check now
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import re
import time
from typing import Dict, List, Optional, Tuple

from automations.icd_alerts import config as C

# Offices whose owner asked for the PNL. Jairo first (2026-10-29, Megan OK).
PNL_KEYS = frozenset({
    "jairo15",
    "colten",      # asked in Slack 2026-11-13 ("AI doing P&L"); DD check first (Eve 2026-11-17)
})
# Offices where, when Apex is signed out, the window offered is the ONE-TIME
# authenticator setup (apex_2fa_setup) instead of the plain sign-in -- after
# it Lucy signs in by herself (apex_login). Empty until Eve has a time with
# the owner: the setup needs him at the Mac for ~5 minutes.
APEX_SETUP_KEYS = frozenset({"jairo15"})   # Jairo said "today" in Slack (Eve 2026-11-23)
# Offices that still get the plain hand sign-in window when Apex is signed out
# (the 2026-10-29 step). Every OTHER PNL office gets NO Apex window at all
# until it is in APEX_SETUP_KEYS -- only the DD check runs, nothing on screen
# (Colten, Eve 2026-11-17: "sin que él vea nada").
APEX_HAND_SIGNIN_KEYS = frozenset({"jairo15"})
# Offices whose owner presses Apex's "Use Authenticator" once more WITH Lucy
# (apex_2fa_setup --finish): offered while Lucy signs in fine but Apex keeps
# sending her to its "Select a 2FA option" page. OFF until Eve has a time with
# the owner (Jairo: planned 2026-11-25).
APEX_FINISH_KEYS = frozenset({"jairo15"})
FINISH_SIGN = "TwoFactorAuthentication"
MFA_ON_SIGN = "set up with mult"       # = apex_login.MFA_ON_SIGN

TABLEAU = "https://us-east-1.online.tableau.com"
# The view our Lucys already read for DD by rep (override_bulletin.pulls
# DD_DETAIL_VIEW). `.csv` on a view URL is Tableau's own data download --
# no crosstab dialog to drive, which is a lot of browser not shipped here.
#
# BUT ON A DASHBOARD IT RETURNS THE FIRST SHEET, not the table: Jairo's Mac
# got DDDETAILORG.csv back as one column, 'ICD.Full Name' (2026-10-29 13:14).
# So the sheets themselves are tried by their URL names too, ORG first (what
# our Lucys read), then the owner's own ICD cut; the first that carries
# week + total wins, and if none does the line says what each one had.
_DD_BASE = TABLEAU + "/t/sci/views/DirectDepositICDVIEWVersion2_0/"
DD_CSVS = ("DDDETAIL", "DDDETAILORG")   # ORGDDDetail/ICDddDetail: 404

COL_OWNER = ("cl.ICD Owner Name", "ICD Owner Name")
COL_WEEK = ("cl.DD Week", "DD Week")
# DDDETAIL.csv (the owner's own ICD cut) names the rep 'cl.ICD Rep Name' and
# is line by line, one row per order (Jairo's Mac, 2026-10-29 14:34).
COL_REP = ("REP.Name", "Rep Name", "REP Name", "Rep", "cl.ICD Rep Name",
           "ICD Rep Name")
COL_TOTAL = ("Total $ to ICD", "cl.Total $ to ICD", "SUM(Total $ to ICD)")
# Failing an exact name, the first column that reads like the ICD's money.
_TOTAL_HINTS = ("to icd", "total $", "dd amount", "amount")
NO_REP = "(no rep)"

# Office hours only: a browser on somebody's screen at 3am gets Lucy removed.
HOURS = (9, 20)
RETRY_HOURS = 6        # a failed check tries again after this, not every tick

_STATE = C.APP_DIR / "pnl.json"


# --- the arithmetic (tested; no browser) -------------------------------------
def _norm(s) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", str(s or "").lower())).strip()


def _num(s) -> float:
    t = str(s or "").strip().replace("$", "").replace(",", "")
    neg = t.startswith("(") and t.endswith(")")
    try:
        v = float(t.strip("()") or 0)
    except ValueError:
        return 0.0
    return -v if neg else v


def _week(s) -> Optional[dt.date]:
    t = str(s or "").strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(t.split(" ")[0], fmt).date()
        except ValueError:
            continue
    return None


def _col(hdr: List[str], names) -> Optional[int]:
    clean = [str(h or "").strip().lower() for h in hdr]
    for n in names:
        if n.lower() in clean:
            return clean.index(n.lower())
    return None


def rep_name(raw) -> str:
    """'Jane Doe (12345)' -> 'Jane Doe'. Tableau carries the rep id."""
    return re.sub(r"\s*\(\s*\d+\s*\)\s*$", "", str(raw or "")).strip()


def dd_by_rep(text: str, owner: str) -> Tuple[Dict[dt.date, Dict[str, float]], Dict]:
    """{DD week: {rep: Total $ to ICD}} for one owner, and what the file had.

    Rows with no rep (Captain Bonus and the like) sum under '(no rep)' -- the
    office's money, not anybody's pay."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    seen = {"rows": max(len(rows) - 1, 0), "columns": rows[0] if rows else [],
            "owners": 0}
    if not rows:
        return {}, seen
    hdr = rows[0]
    oc, wc, tc = _col(hdr, COL_OWNER), _col(hdr, COL_WEEK), _col(hdr, COL_TOTAL)
    # LONG FORMAT. DDDETAIL.csv has no money column at all: one row per
    # order PER MEASURE, 'Measure Names' saying which and 'Measure Values'
    # how much (Jairo's Mac, 2026-10-29 15:39). Keep only the ICD-total rows.
    mc, measure = _col(hdr, ("Measure Names",)), None
    if tc is None and mc is not None and _col(hdr, ("Measure Values",)) is not None:
        names = sorted({str(r[mc]).strip() for r in rows[1:] if len(r) > mc})
        seen["measures"] = names
        low = {n.lower(): n for n in names}
        measure = next((low[n.lower()] for n in COL_TOTAL if n.lower() in low), None)
        if measure is None:
            measure = next((n for hint in _TOTAL_HINTS for n in names
                            if hint in n.lower()), None)
        tc = _col(hdr, ("Measure Values",)) if measure else None
    if tc is None and mc is None:
        low = [str(h or "").strip().lower() for h in hdr]
        tc = next((i for hint in _TOTAL_HINTS for i, h in enumerate(low)
                   if hint in h), None)
    seen["total_col"] = measure or (hdr[tc] if tc is not None else "")
    rc = _col(hdr, COL_REP)
    seen["missing"] = [n for n, c in (("owner", oc), ("week", wc), ("total", tc),
                                      ("rep", rc)) if c is None]
    if None in (wc, tc):
        return {}, seen
    want = _norm(owner)
    owners = set()
    out: Dict[dt.date, Dict[str, float]] = {}
    for r in rows[1:]:
        if len(r) <= max(c for c in (oc, wc, tc, rc, mc) if c is not None):
            continue
        if measure and str(r[mc]).strip() != measure:
            continue
        if oc is not None:
            owners.add(_norm(r[oc]))
            if _norm(r[oc]) != want:
                continue
        wk = _week(r[wc])
        if wk is None:
            continue
        rep = (rep_name(r[rc]) if rc is not None else "") or NO_REP
        day = out.setdefault(wk, {})
        day[rep] = day.get(rep, 0.0) + _num(r[tc])
    seen["owners"] = len(owners)
    return out, seen


def check_line(weeks: Dict[dt.date, Dict[str, float]], seen: Dict) -> str:
    """One line for the Faults tab: enough to compare with what our Lucys see
    (WE 10/18 = 46 reps + no-rep, $86,838.91 for Jairo)."""
    if seen.get("missing"):
        if seen.get("measures"):
            return ("DD file has no money measure (measures: %s)"
                    % " | ".join(seen["measures"])[:400])
        return ("DD file has no %s column (columns: %s)"
                % ("/".join(seen["missing"]), " | ".join(seen["columns"])[:300]))
    if not weeks:
        return ("DD file read (%d rows, %d owners) but none for this owner"
                % (seen["rows"], seen["owners"]))
    parts = []
    for wk in sorted(weeks, reverse=True)[:3]:
        reps = weeks[wk]
        parts.append("WE %s: %d reps $%s" % (wk.isoformat(), len(reps),
                                             format(sum(reps.values()), ",.2f")))
    line = "DD OK (%d rows, %d owners in file, money from %r) -- %s" % (
        seen["rows"], seen["owners"], seen.get("total_col", ""), "; ".join(parts))
    if seen.get("measures"):
        line += " (measures: %s)" % " | ".join(seen["measures"])[:200]
    return line


# --- the browser half (proven on the owner's Mac, not here) ------------------
def fetch_dd_csvs(page) -> List[Tuple[str, str]]:
    """Tableau's CSV of the DD view, through this computer's OwnerVille login.

    Same two hops our Lucys use: OwnerVille's rqst token, then its p=81 'Login
    to Tableau' link, after which the context holds a Tableau session and the
    view's .csv comes back with the page's own cookies. Returns
    [(name, body or 'ERROR ...')] for every candidate in DD_CSVS."""
    from automations.shared import ownerville_knocks as K

    rqst = K.capture_rqst(page)
    if not rqst:
        raise RuntimeError("OwnerVille is not signed in on this computer")
    try:
        page.goto("%s?p=81&rqst=%s&ssook=1" % (K.V2_URL, rqst),
                  wait_until="domcontentloaded", timeout=90_000)
    except Exception:  # noqa: BLE001 -- the hop can land after its timeout
        pass
    page.wait_for_timeout(15_000)
    if "tableau.com" not in (page.url or "").lower():
        raise RuntimeError("Tableau sign-in did not land (at %s)"
                           % (page.url or "")[:80])
    out = []
    for name in DD_CSVS:
        try:
            resp = page.request.get(_DD_BASE + name + ".csv", timeout=180_000)
            body = resp.text()
        except Exception as e:  # noqa: BLE001 -- one candidate, not all
            out.append((name, "ERROR %s" % type(e).__name__))
            continue
        if not resp.ok:
            out.append((name, "ERROR %s" % resp.status))
        elif body.lstrip().startswith("<"):
            out.append((name, "ERROR page not data"))
        else:
            out.append((name, body))
    return out


def _owner_name(rec: Dict) -> str:
    return str(rec.get("owner") or "").strip()


def check(rec: Dict, log=print) -> Tuple[bool, str, str]:
    """Read the DD once on this computer's OwnerVille browser. Returns
    (worked, one line, every candidate's full column list)."""
    ok, line, cols, _ = read_dd(rec, log=log)
    return ok, line, cols


def read_dd(rec: Dict, log=print):
    """check(), plus the weeks themselves: (ok, line, cols, {week: {rep: $}})."""
    from patchright.sync_api import sync_playwright
    from automations.icd_alerts import ov_read

    with sync_playwright() as p:
        try:
            ctx = ov_read._context(p, True)
        except Exception as e:  # noqa: BLE001 -- profile busy: knocks running
            return False, "busy (%s)" % type(e).__name__, "", {}
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            found = fetch_dd_csvs(page)
        except Exception as e:  # noqa: BLE001
            return (False, "DD read failed: %s: %s"
                    % (type(e).__name__, str(e)[:240]), "", {})
        finally:
            try:
                ctx.close()
            except Exception:  # noqa: BLE001
                pass
    tried, cols = [], []
    for name, text in found:
        if text.startswith("ERROR"):
            tried.append("%s: %s" % (name, text[6:]))
            continue
        weeks, seen = dd_by_rep(text, _owner_name(rec))
        cols.append("%s: %s" % (name, " | ".join(seen["columns"])))
        if weeks:
            return (True, "%s %s" % (name, check_line(weeks, seen)),
                    "\n".join(cols), weeks)
        tried.append("%s: %s" % (name, check_line(weeks, seen)))
    return False, " || ".join(tried), "\n".join(cols), {}


# --- Apex: what each rep got paid (NEVER leaves this computer) --------------
# The export is Carlos's (carlos_payroll_pull, shipped whole): same Payroll
# Entry, same Export button, in Lucy's own Apex profile (apex_signin). It is
# saved under PNL_DIR on this Mac and nowhere else. What the relay hears is
# the pay period, how many people, and which DD reps were or were not found
# by name -- never an amount.
PNL_DIR = C.APP_DIR / "pnl"
APEX_SECTIONS = ("Sales Reps", "Contractors")
APEX_RETRY_MINUTES = 60   # signed out: ask again hourly, not every tick


def apex_pay(text: str):
    """((start, end), {name: gross pay}) for the Sales Reps and Contractors
    sections of an Apex export."""
    per, sec, hdr, out = None, None, None, {}
    for line in text.lstrip("﻿").splitlines():
        t = line.strip()
        if t.startswith("Pay Period,"):
            try:
                a, b = t.split(",", 1)[1].split(" - ")
                per = tuple(dt.datetime.strptime(x.strip().strip('"'),
                                                 "%m/%d/%Y").date()
                            for x in (a, b))
            except ValueError:
                pass
        elif t in ("Owner", "Office Admins", "Sales Reps", "Contractors"):
            sec, hdr = t, None
        elif t.startswith("Total,") or t.startswith("Company Total"):
            sec, hdr = None, None
        elif sec and hdr is None and t.startswith("First Name"):
            hdr = next(csv.reader([t]))
        elif sec in APEX_SECTIONS and hdr and t:
            d = dict(zip(hdr, next(csv.reader([t]))))
            name = ("%s %s" % ((d.get("First Name") or "").strip(),
                               (d.get("Last Name") or "").strip())).strip()
            if name:
                out[name.title()] = out.get(name.title(), 0.0) + _num(
                    d.get("Gross Pay"))
    return per, out


def _first_last(name: str) -> str:
    w = _norm(name).split()
    return "%s %s" % (w[0], w[-1]) if len(w) > 1 else " ".join(w)


def match_reps(dd_reps, apex_names) -> Tuple[List[str], List[str], List[str]]:
    """(matched DD reps, DD reps not in Apex, Apex people not in the DD).
    Full name first, then first + last (Tableau keeps middle names)."""
    full = {_norm(n): n for n in apex_names}
    fl = {_first_last(n): n for n in apex_names}
    used, hit, miss = set(), [], []
    for r in sorted(dd_reps):
        if r == NO_REP:
            continue
        a = full.get(_norm(r)) or fl.get(_first_last(r))
        if a:
            hit.append(r)
            used.add(a)
        else:
            miss.append(r)
    return hit, miss, sorted(set(apex_names) - used)


def dd_week_for(per, weeks) -> Optional[dt.date]:
    """The DD week that goes with an Apex pay period, or None.

    The same day when they line up (a Mon-Sun period ends on the DD Sunday),
    else the day after: Apex now closes Sun-Sat, so period 11/22-11/28 is DD
    week 11/29 (Jairo, 2026-12-02 -- Apex OK, but the exact-day lookup found
    'no DD week ending 2026-11-28 (DD has 2026-11-29)' and never matched)."""
    if not (per and weeks):
        return None
    for day in (per[1], per[1] + dt.timedelta(days=1)):
        if day in weeks:
            return day
    return None


def apex_line(per, pay: Dict[str, float], weeks) -> str:
    """Counts and names only -- no money (the payroll stays on this Mac)."""
    span = ("%s-%s" % (per[0].strftime("%m/%d"), per[1].strftime("%m/%d"))
            if per else "?")
    line = "Apex OK: period %s, %d people paid" % (span, len(pay))
    we = dd_week_for(per, weeks)
    dd = weeks.get(we) if we else None
    if dd is None and weeks:
        line += "; no DD week ending %s (DD has %s)" % (
            per[1] if per else "?",
            ", ".join(w.isoformat() for w in sorted(weeks, reverse=True)[:3]))
    elif dd is not None:
        hit, miss, extra = match_reps(dd, pay)
        line += "; DD WE %s reps found in Apex %d/%d" % (
            we.isoformat(), len(hit), len(hit) + len(miss))
        if miss:
            line += "; DD not in Apex: %s" % ", ".join(miss)[:300]
        if extra:
            line += "; Apex not in DD: %s" % ", ".join(extra)[:300]
    return line


def to_payroll(page) -> None:
    """Carlos's route to Payroll Entry, plus one fallback: on Jairo's login Apex
    lands on its account 2FA page ('Please follow the steps to set up
    multi-factor', 2026-11-24 15:26) where there is no Payroll link to click.
    Then: close the box and open /payrolls directly (a read)."""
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
        page.wait_for_timeout(1000)     # never time.sleep: see AP._wait
    raise RuntimeError("Payroll Entry did not load, not even at /payrolls")


def read_apex(log=print):
    """Export the newest finished pay period in Lucy's Apex profile.
    ('ok', path) / ('signed out', None) / ('busy ...', None) / ('failed ...', None)."""
    from patchright.sync_api import sync_playwright
    from automations.carlos_payroll_pull import run as AP
    from automations.icd_alerts import apex_signin as AS
    from automations.icd_alerts import apex_guard as G

    if AS.signin_open():
        return "busy (sign-in window open)", None
    if not AS.APEX_PROFILE_DIR.exists():
        return "signed out", None
    PNL_DIR.mkdir(parents=True, exist_ok=True)
    AP.OUT_DIR = PNL_DIR            # Carlos's default is his own Mac's folder
    with sync_playwright() as p:
        try:
            ctx = p.chromium.launch_persistent_context(
                str(AS.APEX_PROFILE_DIR), headless=True, args=["--disable-sync"],
                **G.launch_args())
        except Exception as e:  # noqa: BLE001 -- profile held
            return "busy (%s)" % type(e).__name__, None
        guard = None
        try:
            # THE LOCK, before Apex is touched: reads only (apex_guard). If
            # it cannot be put on, Apex is not opened.
            try:
                guard = G.install(ctx, "block")
            except Exception as e:  # noqa: BLE001
                return "failed: lock did not go on (%s)" % type(e).__name__, None
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            try:
                to_payroll(page)
            except SystemExit:      # its "session expired" -- the login form
                # Lucy signs in by herself when the owner set the app up with
                # her (apex_login) -- under the same lock, one try per run.
                from automations.icd_alerts import apex_login as L
                login = L.creds()
                if not login:
                    return "signed out", None
                if L.stopped():
                    return "signed out (Lucy's own sign-in stopped after %d failed tries)" % L.MAX_FAILS, None
                ok, step = L.sign_in(page, login, log=log)
                if not ok:
                    return "signed out (Lucy's own sign-in %s)" % step, None
                to_payroll(page)
            except RuntimeError:
                # 2FA already on but the session predates it (Jairo 12/01):
                # Lucy signs in again by herself, once, under the same lock.
                from automations.icd_alerts import apex_login as L
                login = L.creds()
                if not (login and L.mfa_on_but_bounced(page)) or L.stopped():
                    raise
                ok, step = L.sign_in_again(page, login, log=log)
                if not ok:
                    return "signed out (Lucy's own sign-in again %s)" % step, None
                to_payroll(page)
            today = dt.date.today()
            done = [pp for pp in AP.list_periods(page) if pp[2] < today]
            if not done:
                return "failed: no finished pay period in the list", None
            idx, _, end = done[0]
            return "ok", AP.export_period(page, idx, end)
        except Exception as e:  # noqa: BLE001
            # Say what screen it was on (Jairo's Mac 2026-11-24 12:13: signed
            # in alone, then "Payroll Entry did not load" with no clue why).
            from automations.icd_alerts import apex_login as L
            return "failed: %s: %s [%s]" % (type(e).__name__, str(e)[:120],
                                            L.where(page) if "page" in locals() else "no page"), None
        finally:
            if guard:
                guard.save()
            try:
                ctx.close()
            except Exception:  # noqa: BLE001
                pass


# --- when -------------------------------------------------------------------
def _load() -> Dict:
    try:
        return json.loads(_STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save(s: Dict) -> None:
    try:
        C.app_dir()
        _STATE.write_text(json.dumps(s), encoding="utf-8")
    except Exception:  # noqa: BLE001 -- only costs another check
        pass


def wanted(rec: Dict) -> bool:
    return str(rec.get("office_key") or "").strip().lower() in PNL_KEYS


def check_due(state: Dict, now: Optional[dt.datetime] = None) -> bool:
    now = now or dt.datetime.now()
    if not (HOURS[0] <= now.hour < HOURS[1]):
        return False
    if state.get("dd_ok_v4"):
        return False
    return (time.time() - float(state.get("dd_tried_v4") or 0)) >= RETRY_HOURS * 3600


def apex_due(state: Dict, now: Optional[dt.datetime] = None) -> bool:
    """Apex after the DD is proven; hourly while it is not signed in (each
    try may put the sign-in window up, so never faster than that)."""
    now = now or dt.datetime.now()
    if not (HOURS[0] <= now.hour < HOURS[1]):
        return False
    # _v2: the v1 flag was set on 2026-12-02 while the DD week never matched
    # (Sun-Sat period vs DD Sunday), so the fixed match would never run.
    # A new key = one more check on every PNL Mac.
    if not state.get("dd_ok_v4") or state.get("apex_ok_v2"):
        return False
    return (time.time() - float(state.get("apex_tried_v1") or 0)
            ) >= APEX_RETRY_MINUTES * 60


def _apex_login_saved() -> bool:
    from automations.icd_alerts import apex_login as L
    return bool(L.creds())


def _tell_approvers_stopped(rec, L, log=print) -> None:
    """Once a day, to Eve + Megan only (apex-setup stage, DMed by
    post.notify_faults). Never raises."""
    try:
        from automations.icd_alerts import apex_2fa_setup as S
        from automations.icd_alerts import relay as R
        R.report_fault(S.SETUP_STAGE,
                       "%s: Lucy's own Apex sign-in stopped after %d failed "
                       "tries (last: %s) -- owner NOT asked again, needs us (%s)"
                       % (_owner_name(rec), L.MAX_FAILS,
                          L._state().get("last") or "?", dt.date.today()),
                       office_key=rec["office_key"], log=log)
    except Exception:  # noqa: BLE001 -- the telling is never the work
        pass


def setup_still_wanted(key: str) -> bool:
    """The code-app setup is still owed: switched on for this office and no
    login saved yet. Asked on EVERY Apex try, signed in or not -- Jairo
    signed in by hand in the old window the day his setup went on
    (Eve 2026-11-23), and a session that works would otherwise mark Apex
    done and the setup would wait days for that session to run out."""
    return key in APEX_SETUP_KEYS and not _apex_login_saved()


def run_apex_check(log=print) -> int:
    """Export the newest pay period, match it to the DD by name, and file
    what was found as `probe-pnl-apex` -- counts and names, never money."""
    from automations.icd_alerts import relay as R
    from automations.icd_alerts import apex_guard as G

    state = _load()
    filed = 0
    for rec in C.active_enrollments():
        if not wanted(rec):
            continue
        key = rec["office_key"]
        if (key not in APEX_SETUP_KEYS and key not in APEX_HAND_SIGNIN_KEYS
                and not _apex_login_saved()):
            continue        # DD only for now: no Apex window, no fault
        status, path = read_apex(log=log)
        if status.startswith("busy"):
            log("pnl: %s apex %s" % (rec["office_key"], status))
            continue
        state["apex_tried_v1"] = time.time()
        if status.startswith("signed out"):
            from automations.icd_alerts import autoprompt as AU
            from automations.icd_alerts import apex_login as L
            if L.creds():
                line = "Apex " + status
                if L.stopped():
                    # The owner already gave his login; when Lucy's own
                    # sign-in fails it is ours to fix, not his to retype
                    # (Eve 2026-11-23). No window: Eve + Megan get told.
                    line += " -- owner NOT asked again; needs us"
                    _tell_approvers_stopped(rec, L, log=log)
            else:
                setup = rec["office_key"] in APEX_SETUP_KEYS
                shown = AU.offer("apex_2fa" if setup else "apex", log=log)
                line = ("Apex not signed in on this computer yet (%s window %s)"
                        % ("code-app setup" if setup else "sign-in",
                           "opened" if shown else "not opened: nobody at the Mac"))
        elif status != "ok":
            line = "Apex " + status
        else:
            per, pay = apex_pay(path.read_text(encoding="utf-8-sig",
                                               errors="replace"))
            _, _, _, weeks = read_dd(rec, log=log)
            line = apex_line(per, pay, weeks)
            # Done only once the names were matched too: a DD read that lost
            # the browser to knocks tries again within the hour.
            if pay and weeks and not setup_still_wanted(key):
                state["apex_ok_v2"] = dt.date.today().isoformat()
        # 'set up with multi-factor' = he already finished: nothing left for
        # him to press, so no window (Jairo 2026-12-01).
        if (key in APEX_FINISH_KEYS and _apex_login_saved()
                and FINISH_SIGN in status and MFA_ON_SIGN not in status):
            from automations.icd_alerts import autoprompt as AU
            shown = AU.offer("apex_2fa_finish", log=log)
            line += "; 2FA-option window %s" % (
                "opened" if shown else "not opened: nobody at the Mac")
        if not status.startswith("signed out") and setup_still_wanted(key):
            from automations.icd_alerts import autoprompt as AU
            shown = AU.offer("apex_2fa", log=log)
            line += "; code-app setup window %s" % (
                "opened" if shown else "not opened: nobody at the Mac")
        lock = G.summary()
        if lock:
            line += "; " + lock
        log("pnl: %s %s" % (rec["office_key"], line))
        R.report_fault("probe-pnl-apex", "%s: %s" % (_owner_name(rec), line),
                       office_key=rec["office_key"], log=log)
        filed += 1
    _save(state)
    return filed


def run_check(log=print) -> int:
    from automations.icd_alerts import relay as R

    state = _load()
    filed = 0
    for rec in C.active_enrollments():
        if not wanted(rec):
            continue
        ok, line, cols = check(rec, log=log)
        log("pnl: %s %s" % (rec["office_key"], line))
        if line.startswith("busy"):
            continue                       # knocks had the browser; next tick
        state["dd_tried_v4"] = time.time()
        if ok:
            state["dd_ok_v4"] = dt.date.today().isoformat()
        R.report_fault("probe-pnl-dd", "%s: %s" % (_owner_name(rec), line),
                       detail=cols, office_key=rec["office_key"], log=log)
        filed += 1
    _save(state)
    return filed


def maybe_run(log=print) -> bool:
    """Called from every agent tick. Free unless this office asked for a PNL
    and the check is owed."""
    if os.environ.get("LUCY_NO_PNL"):
        return False
    if not any(wanted(r) for r in C.active_enrollments()):
        return False
    state = _load()
    if check_due(state):
        run_check(log=log)
        return True
    if apex_due(state):
        # Marked tried BEFORE the start, so the next ticks do not start a
        # second one while this one runs (the child marks it again).
        state["apex_tried_v1"] = time.time()
        _save(state)
        start_apex_check(log=log)
        return True
    return False


# THE APEX CHECK NEVER HOLDS THE TICK (Jairo 2026-12-01). It ran inside the
# agent's tick; at 13:18 CT the hourly check started, never came back, and
# the whole Mac went quiet -- no knocks, no alerts, "last checked in 13:18".
# launchd does not start a tick while the last one is still running, so one
# stuck Apex page stopped everything. Now it runs in its own process, and a
# watchdog in that process ends it after APEX_MAX_S: Chrome on Lucy's Apex
# profile is closed, a fault row says so, and the process exits.
APEX_MAX_S = 600


def start_apex_check(log=print) -> bool:
    """Start `pnl --apex` detached, nothing on screen. The tick goes on."""
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    kw: Dict = {"cwd": str(root), "stdin": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0x8)
                               | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP",
                                         0x200)
                               | getattr(subprocess, "CREATE_NO_WINDOW", 0x8000000))
    else:
        kw["start_new_session"] = True
    try:
        C.APP_DIR.mkdir(parents=True, exist_ok=True)
        out = open(C.APP_DIR / "pnl-apex.log", "a", encoding="utf-8")
        out.write("\n[%s] apex check\n"
                  % dt.datetime.now().isoformat(timespec="seconds"))
        out.flush()
        subprocess.Popen([sys.executable, "-u", "-m",
                          "automations.icd_alerts.pnl", "--apex"],
                         stdout=out, stderr=subprocess.STDOUT, **kw)
    except Exception as e:  # noqa: BLE001 -- never lose a tick to this
        log("pnl: apex check could not start: %s" % type(e).__name__)
        return False
    log("pnl: apex check started on its own")
    return True


def _close_apex_chrome() -> int:
    """End the Chrome on Lucy's Apex profile (Mac/Linux). Best effort."""
    import signal
    from automations.icd_alerts import apex_signin as AS
    from automations.icd_alerts import apex_2fa_setup as S
    n = 0
    for pid in S._pgrep("user-data-dir=%s" % AS.APEX_PROFILE_DIR, {os.getpid()}):
        try:
            os.kill(pid, signal.SIGTERM)
            n += 1
        except OSError:
            pass
    return n


def _stuck(log=print, exit=os._exit) -> None:
    """The watchdog's end: say it, close Chrome, leave."""
    from automations.icd_alerts import relay as R
    try:
        closed = _close_apex_chrome()
    except Exception:  # noqa: BLE001
        closed = 0
    for rec in C.active_enrollments():
        if wanted(rec):
            R.report_fault(
                "probe-pnl-apex",
                "%s: Apex check stuck for %d min -- stopped it (closed %d "
                "Chrome); the rest of Lucy kept running"
                % (_owner_name(rec), APEX_MAX_S // 60, closed),
                office_key=rec["office_key"], log=log)
    log("pnl: apex check stuck %ds -- stopped" % APEX_MAX_S)
    exit(3)


def run_apex_check_limited(log=print, max_s: float = APEX_MAX_S,
                           stuck=None) -> int:
    """run_apex_check with a watchdog: past max_s, `stuck` ends the process."""
    import threading
    t = threading.Timer(max_s, stuck or (lambda: _stuck(log=log)))
    t.daemon = True
    t.start()
    try:
        return run_apex_check(log=log)
    finally:
        t.cancel()


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="run the DD check now")
    ap.add_argument("--apex", action="store_true",
                    help="run the Apex check now")
    a = ap.parse_args(argv)
    if a.check:
        print("filed %d check(s)" % run_check())
        return 0
    if a.apex:
        print("filed %d check(s)" % run_apex_check_limited())
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
