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
    python -m automations.icd_alerts.pnl --week       # write this week's PNL now

STEP THREE IS THE SHEET (2026-12-07): every week, Thursday afternoon on,
pnl_week does the arithmetic and pnl_sheet writes it to a Google Sheet in the
OWNER's Google (one Allow, once). Offices in PNL_SHEET_KEYS.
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
# Offices whose WEEKLY PNL is written to a Google Sheet in the owner's own
# Google (pnl_week + pnl_sheet). Jairo first: the check against his
# hand-made weeks matched (2026-12-04), and Raf said the owner's pay goes on
# it (via Maud, 2026-12-07).
# Colten since 2027-01-02 (Eve): his names were checked against Apex first.
PNL_SHEET_KEYS = frozenset({"jairo15", "colten"})
# Payroll goes out on Thursday (Carlos's Loom): from Thursday afternoon to
# Sunday, the newest finished Apex period is final.
WEEK_DAYS = (3, 4, 5, 6)          # Mon=0: Thu, Fri, Sat, Sun
WEEK_FIRST_HOUR_THU = 15
WEEK_RETRY_MINUTES = 60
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


# ONE look at the DD reps Apex does not know by that name (Colten 2026-12-31:
# 13 of 38). On the sheet such a rep gets "Got Paid 0", so one who WAS paid
# under another spelling makes the owner's profit look bigger than it is.
# Names only, never money. Once per office (`names_v1`), before its sheet
# goes on.
NAMES_KEYS = frozenset({"colten"})
NAMES_STAGE = "probe-pnl-names"


def names_owed(state: Dict) -> bool:
    if state.get("names_v1"):
        return False
    return any(str(r.get("office_key") or "").lower() in NAMES_KEYS
               for r in C.active_enrollments())


def similar_names(name: str, candidates, top: int = 3) -> List[str]:
    """Up to `top` candidates that share a name part with `name` (or nearly:
    Shakh / Shaikh). More shared parts first. A hint for a person, not a
    match -- nothing is paired by this."""
    import difflib
    parts = [w for w in _norm(name).replace("-", " ").split() if len(w) > 2]
    scored = []
    for c in candidates:
        theirs = [w for w in _norm(c).replace("-", " ").split() if len(w) > 2]
        score = 0.0
        for w in parts:
            best = max([difflib.SequenceMatcher(None, w, t).ratio()
                        for t in theirs] or [0.0])
            if best >= 0.8:
                score += best
        if score:
            scored.append((-score, c))
    return [c for _, c in sorted(scored)[:top]]


def names_report(dd: Dict[str, float], sections: Dict[str, Dict[str, float]]):
    """(summary, detail): each DD rep Apex does not know, with the unmatched
    Apex names that look like it. No amounts."""
    where = {n: s for s, people in sections.items() for n in people}
    reps = [n for n, s in where.items() if s in APEX_SECTIONS]
    _, miss, _ = match_reps(dd, reps)
    used = set()
    for r in dd:                    # Apex names a DD rep already has
        if r != NO_REP and r not in miss:
            used.update(n for n in reps if _norm(n) == _norm(r)
                        or _first_last(n) == _first_last(r))
    free = [n for n in where if n not in used]
    lines = []
    for r in miss:
        like = ["%s%s" % (n, "" if where[n] in APEX_SECTIONS
                          else " [%s]" % where[n])
                for n in similar_names(r, free)]
        lines.append("%s%s -> %s" % (
            r, "" if dd.get(r) else " (nothing in DD, not on the sheet)",
            " / ".join(like) or "nobody similar"))
    return "%d DD reps not in Apex by name" % len(miss), "\n".join(lines)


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


def read_apex(log=print, backtest: Optional[Dict] = None):
    """Export the newest finished pay period in Lucy's Apex profile.
    ('ok', path) / ('signed out', None) / ('busy ...', None) / ('failed ...', None).
    With `backtest` (a dict), the PNL-test weeks are exported in the same
    session and what came of it is put in that dict (export_backtest)."""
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
            path = AP.export_period(page, idx, end)
            if backtest is not None:
                backtest.update(export_backtest(page, log=log))
            return "ok", path
        # SystemExit too: goto_payroll_entry says "session expired" with one,
        # and AFTER Lucy's own sign-in nothing caught it -- the check died
        # every hour without a word (Colten 2026-12-31).
        except (Exception, SystemExit) as e:  # noqa: BLE001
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


# --- one test against the PNL made by hand (Eve 2026-12-03) ----------------
# Before Lucy's PNL goes anywhere near the owner's sheet, it is checked
# against weeks his office already did BY HAND (tab 'PNL 2025' of his All In
# One, last filled WE 6/15/2025). That needs what each person got paid in
# those weeks to reach us ONCE -- so it travels SEALED: RSA-OAEP (SHA-256) to
# a key that lives only on Eve's computer, never in this repo. The Faults tab
# (and its version history) only ever holds the sealed text. Only people on
# that hand-made sheet are sent: their names ride here as salted hashes, and
# Apex's other offices (391 people paid, 12/03) never leave this Mac.
# Done once per office (`pnl_test_v1`); the rows are deleted after the test.
BACKTEST_KEYS = frozenset({"jairo15"})
# DD weeks (Sundays) the hand PNL has; Apex's period for one ends that day or
# the day before (dd_week_for).
BACKTEST_WEEKS = tuple(dt.date(2025, m, d) for m, d in
                       ((5, 25), (6, 1), (6, 8), (6, 15)))
BACKTEST_FIELDS = ("Gross Pay", "Net Pay", "Net Pay Addition",
                   "Net Pay Deduction")
BACKTEST_STAGE = "probe-pnl-test"
BACKTEST_SEAL = "PNLT1:"
SEALED_MAX = 5900
BACKTEST_SALT = "5a36c5253910f746"
BACKTEST_NAMES = frozenset((
    "0348d8c7a3535ed6", "044a63faa74bc9c2", "04e96dc51b641814", "058880d6e969e3af",
    "0703afcdac135fc3", "0cde88cb48e3388e", "0e06ea7ca181e4d3", "109344c0b5cab671",
    "1153603d67233a4b", "19e7d708a51077e7", "246e3d653ed3832a", "290331083a2e65f3",
    "294af8e01fae16ed", "2bebcd72c2651c46", "2f46403ae70121aa", "30201558f9cfd312",
    "30d2eb139a3a8414", "32b0d7f03b76fd73", "34527fa0ca47a0e9", "37ffc2c1d675b104",
    "3fa7f8afc0ccbc16", "40bfcc03af1ed4d8", "42131044dbdfd65a", "42ff734de275be81",
    "431553278f2460b6", "444014d3ee8c3d93", "44dbd245661b542e", "4925fe3f8e6868ee",
    "4e4c52ca9da36c10", "56962fcdbcdb3f18", "5b6bf6f85032300b", "5bcb36b12c8b1409",
    "6125f1cd37c047e5", "61621e364227a904", "63ffb09bf9f01cd6", "640399cf208df77d",
    "66f46143eaea44b6", "6a31707d5d74e68b", "6aed01aeb8c116b6", "6b7ab852f78c36bc",
    "6d9435e43a880e78", "6dabd1335a51594a", "77b1b24b83bc205a", "78f74a53bf797632",
    "7ecd5981f4d90309", "7edcfbcad11244e4", "844b3b783ba8f588", "9e4a4892df7f75d0",
    "a34441dd5620449a", "b25e947cff8c25f9", "b4e583dc1e8cc1e7", "b841fe9090780fa3",
    "c059c347bc96131f", "c13b8318b85b6c73", "c50005d32e578d7a", "c8c1b86baaa7a9ff",
    "d2638756467f8cb8", "d40a3eccc510c4a5", "d6d60dbc90124981", "da0acf77da1b1eff",
    "dc8a8c9009eff373", "def9aecb69d78a52", "df3930a7593c2178", "e2048c861d4d862b",
    "e30653d4a88a424d", "e5d3cf7014abe555", "ebdc182b9f56f16f", "ed5e6ec825bc9370",
    "ed744e4598801e42", "f142925faf925648", "f4f02be433592d9d", "f526dae109ab914f",
    "f921ac70ed309f28", "f9cbcbb11b7b8a37", "fc2781ec88410a52",
))
BACKTEST_KEY_N = int(
    "bfe585cced67698bf2e8d3542c57f2c8e955cf93ffdb8fb5970a4f0454fcf139"
    "83567774d2ba57a98107ea9e025cfa54374cd98c0f3f392c22d9550bfb4f44e3"
    "d1239935bc394717dfbe2f9ce0e0749c28e88e9a92a00976095f06ecea859239"
    "5c4a126dc76806018207e4caf90a84cd871cf3e0521d8fc0c690fab7281868b4"
    "fae4cc7763befcfddc69ec9a67108134a563712149206f50b8b1a8cc7f8c45fe"
    "4cebc3f6177a737382369de789c1e2026795023998c98b6549512930d2e37d7d"
    "9a7a8aa2940e42cc6b0760204461e9ab978ce888c7c254a869605dbe700528b9"
    "ebf3062e6672ff4b60c77402753ea78c27bda55417f3da5f612de3ac6677af4f"
    , 16)
BACKTEST_KEY_E = 65537


def _name_keys(name: str) -> set:
    """Full name, and first name + each later word: 'Paulino Andres Andreu
    Maza' must still meet 'Paulino Andreu' on the hand-made sheet."""
    w = _norm(name).split()
    if not w:
        return set()
    return {" ".join(w)} | {"%s %s" % (w[0], x) for x in w[1:]}


def on_hand_sheet(name: str) -> bool:
    import hashlib
    return any(hashlib.sha256((BACKTEST_SALT + k).encode()).hexdigest()[:16]
               in BACKTEST_NAMES for k in _name_keys(name))


def apex_people(text: str):
    """((start, end), [[section, name, {field: amount}]]) -- every section."""
    per, sec, hdr, out = None, None, None, []
    for line in text.lstrip("\ufeff").splitlines():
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
        elif sec and hdr and t:
            d = dict(zip(hdr, next(csv.reader([t]))))
            name = ("%s %s" % ((d.get("First Name") or "").strip(),
                               (d.get("Last Name") or "").strip())).strip()
            if name:
                out.append([sec, name.title(),
                            {f: _num(d.get(f)) for f in BACKTEST_FIELDS
                             if f in d}])
    return per, out


def _mgf1(seed: bytes, n: int) -> bytes:
    import hashlib
    out, c = b"", 0
    while len(out) < n:
        out += hashlib.sha256(seed + c.to_bytes(4, "big")).digest()
        c += 1
    return out[:n]


def _oaep(msg: bytes, n: int, e: int) -> bytes:
    """RSAES-OAEP-ENCRYPT, SHA-256 + MGF1-SHA-256, empty label (RFC 8017
    7.1.1). Python here has no crypto library; test_pnl opens this with
    `cryptography`'s own OAEP decrypt."""
    import hashlib
    k, h = (n.bit_length() + 7) // 8, 32
    if len(msg) > k - 2 * h - 2:
        raise ValueError("chunk too long")
    db = (hashlib.sha256(b"").digest() + b"\x00" * (k - len(msg) - 2 * h - 2)
          + b"\x01" + msg)
    seed = os.urandom(h)
    mdb = bytes(a ^ b for a, b in zip(db, _mgf1(seed, k - h - 1)))
    mseed = bytes(a ^ b for a, b in zip(seed, _mgf1(mdb, h)))
    c = pow(int.from_bytes(b"\x00" + mseed + mdb, "big"), e, n)
    return c.to_bytes(k, "big")


def seal(obj, n: int = 0, e: int = 0) -> str:
    """JSON -> zlib -> OAEP in chunks -> base64, behind BACKTEST_SEAL."""
    import base64
    import zlib
    n, e = n or BACKTEST_KEY_N, e or BACKTEST_KEY_E
    raw = zlib.compress(json.dumps(obj, separators=(",", ":")).encode(), 9)
    step = (n.bit_length() + 7) // 8 - 2 * 32 - 2
    blob = b"".join(_oaep(raw[i:i + step], n, e)
                    for i in range(0, len(raw), step))
    return BACKTEST_SEAL + base64.b64encode(blob).decode()


def _digest(text: str) -> str:
    """Says the sealed text came through the relay whole."""
    import hashlib
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def backtest_owed(state: Dict) -> bool:
    if state.get("pnl_test_v1"):
        return False
    return any(str(r.get("office_key") or "").lower() in BACKTEST_KEYS
               for r in C.active_enrollments())


def backtest_targets(periods, weeks=BACKTEST_WEEKS):
    """[(dropdown index, start, end, DD week)] for each wanted week found."""
    out = []
    for we in weeks:
        for idx, start, end in periods:
            if end in (we, we - dt.timedelta(days=1)):
                out.append((idx, start, end, we))
                break
    return out


def export_backtest(page, log=print) -> Dict:
    """In the Apex page read_apex already opened: export each wanted week.
    {'periods': (count, oldest, newest), 'files': {DD week iso: path},
    'error': str}. Never raises."""
    from automations.carlos_payroll_pull import run as AP
    got: Dict = {"files": {}}
    try:
        periods = AP.list_periods(page)
        if periods:
            got["periods"] = (len(periods),
                              min(p[1] for p in periods).isoformat(),
                              max(p[2] for p in periods).isoformat())
        for idx, _, end, we in backtest_targets(periods):
            got["files"][we.isoformat()] = AP.export_period(page, idx, end)
    except Exception as e:  # noqa: BLE001 -- the normal check still files
        got["error"] = "%s: %s" % (type(e).__name__, str(e)[:160])
        log("pnl: test export stopped: %s" % got["error"])
    return got


def send_backtest(rec: Dict, got: Dict, log=print) -> Tuple[bool, str]:
    """One sealed row per week; (finished, one line for the probe row)."""
    from automations.icd_alerts import relay as R
    sent = []
    for we, path in sorted(got.get("files", {}).items()):
        per, people = apex_people(path.read_text(encoding="utf-8-sig",
                                                 errors="replace"))
        mine = [p for p in people if on_hand_sheet(p[1])]
        body = {"week": we, "period": [d.isoformat() for d in per] if per else None,
                "people": mine, "all_count": len(people)}
        sealed = seal(body)
        if len(sealed) > SEALED_MAX:     # relay._scrub keeps 6000
            sent.append("%s TOO BIG (%d)" % (we, len(sealed)))
            continue
        ok = R.report_fault("%s-%s" % (BACKTEST_STAGE, we[2:]),
                            "%s: PNL test WE %s: %d of %d people (sealed %s)"
                            % (_owner_name(rec), we, len(mine), len(people),
                               _digest(sealed)),
                            detail=sealed, office_key=rec["office_key"],
                            log=log)
        sent.append("%s %d/%d%s" % (we, len(mine), len(people),
                                    "" if ok else " NOT SENT"))
    count, oldest, newest = got.get("periods") or (0, "?", "?")
    line = "PNL test: Apex lists %d periods (%s..%s); sent %s" % (
        count, oldest, newest, ", ".join(sent) or "none of the wanted weeks")
    if got.get("error"):
        line += "; stopped: " + got["error"]
    # Finished when every send landed, or when Apex has none of the weeks
    # (asking again will not change that -- the line says what it lists).
    done = not got.get("error") and all(
        "NOT SENT" not in s and "TOO BIG" not in s for s in sent)
    return done, line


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
    if not state.get("dd_ok_v4"):
        return False
    if (state.get("apex_ok_v2") and not backtest_owed(state)
            and not names_owed(state)):
        return False
    return (time.time() - float(state.get("apex_tried_v1") or 0)
            ) >= APEX_RETRY_MINUTES * 60


def _week_thursday(now: dt.datetime) -> str:
    """This PNL week's Thursday (Thu-Sun belong to the same one)."""
    return (now.date() - dt.timedelta(days=(now.weekday() - 3) % 7)).isoformat()


def week_due(state: Dict, now: Optional[dt.datetime] = None) -> bool:
    """The weekly sheet: once Apex works, Thu 15:00 to Sun, hourly until done."""
    now = now or dt.datetime.now()
    if not (HOURS[0] <= now.hour < HOURS[1]):
        return False
    if now.weekday() not in WEEK_DAYS:
        return False
    if now.weekday() == 3 and now.hour < WEEK_FIRST_HOUR_THU:
        return False
    if not state.get("apex_ok_v2"):
        return False
    if state.get("sheet_done_thu") == _week_thursday(now):
        return False
    return (time.time() - float(state.get("sheet_tried") or 0)
            ) >= WEEK_RETRY_MINUTES * 60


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
        bt = ({} if key in BACKTEST_KEYS and not state.get("pnl_test_v1")
              else None)
        status, path = read_apex(log=log, backtest=bt)
        if status.startswith("busy"):
            log("pnl: %s apex %s" % (rec["office_key"], status))
            # Said out loud: a profile held for hours looked the same from
            # here as a check that never ran (Colten 2026-12-31).
            R.report_fault("probe-pnl-apex", "%s: Apex %s"
                           % (_owner_name(rec), status),
                           office_key=key, log=log)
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
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            per, pay = apex_pay(text)
            _, _, _, weeks = read_dd(rec, log=log)
            line = apex_line(per, pay, weeks)
            we = dd_week_for(per, weeks)
            if key in NAMES_KEYS and we and not state.get("names_v1"):
                from automations.icd_alerts import pnl_week as W
                said, who = names_report(weeks[we], W.apex_sections(text)[1])
                if R.report_fault(NAMES_STAGE, "%s: WE %s: %s" % (
                        _owner_name(rec), we.isoformat(), said),
                        detail=who, office_key=key, log=log):
                    state["names_v1"] = dt.date.today().isoformat()
            # Done only once the names were matched too: a DD read that lost
            # the browser to knocks tries again within the hour.
            if pay and weeks and not setup_still_wanted(key):
                state["apex_ok_v2"] = dt.date.today().isoformat()
            if bt is not None:
                done, bt_line = send_backtest(rec, bt, log=log)
                R.report_fault(BACKTEST_STAGE, "%s: %s" % (_owner_name(rec), bt_line),
                               office_key=key, log=log)
                if done:
                    state["pnl_test_v1"] = dt.date.today().isoformat()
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


def run_week(log=print, now: Optional[dt.datetime] = None) -> int:
    """This week's PNL onto the owner's Google Sheet (pnl_week, pnl_sheet).
    What reaches us: counts and the sheet's link -- never money."""
    from automations.icd_alerts import relay as R
    from automations.icd_alerts import pnl_week as W
    from automations.icd_alerts import pnl_sheet as S

    now = now or dt.datetime.now()
    state = _load()
    filed = 0
    for rec in C.active_enrollments():
        key = str(rec.get("office_key") or "").strip().lower()
        if not (wanted(rec) and key in PNL_SHEET_KEYS):
            continue
        state["sheet_tried"] = time.time()
        _save(state)
        if not S.allowed():
            from automations.icd_alerts import autoprompt as AU
            shown = AU.offer("pnl_google", log=log)
            line = ("PNL not written: no Google Allow yet (Allow window %s)"
                    % ("opened" if shown else "not opened: nobody at the Mac"))
        else:
            line = _one_week(rec, W, S, state, now, log)
        log("pnl: %s %s" % (key, line))
        R.report_fault("pnl-week", "%s: %s" % (_owner_name(rec), line),
                       office_key=key, log=log)
        filed += 1
    _save(state)
    return filed


def _one_week(rec, W, S, state, now, log) -> str:
    status, path = read_apex(log=log)
    if status != "ok":
        return "PNL not written: Apex %s" % status
    per, apex = W.apex_sections(path.read_text(encoding="utf-8-sig",
                                               errors="replace"))
    _, dd_line, _, weeks = read_dd(rec, log=log)
    we = dd_week_for(per, weeks)
    if we is None:
        return "PNL not written: no DD week for Apex period %s (%s)" % (
            "-".join(d.isoformat() for d in per) if per else "?", dd_line[:120])
    w = W.build(we, per, weeks[we], apex, _owner_name(rec),
                near=str(rec.get("office_key") or "").lower() in NAMES_KEYS)
    if not w.rows:
        return "PNL not written: WE %s has nobody on it" % we.isoformat()
    try:
        url = S.write_week(_owner_name(rec), we, W.grid(w))
    except S.NoAccess as e:
        return "PNL not written: Google Allow lost (%s) -- will ask again" % e
    except Exception as e:  # noqa: BLE001
        return "PNL not written: %s: %s" % (type(e).__name__, str(e)[:160])
    state["sheet_done_thu"] = _week_thursday(now)
    state["sheet_we"] = we.isoformat()
    return "%s; written %s" % (W.summary_line(w), url)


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
    if any(wanted(r) and str(r.get("office_key") or "").strip().lower()
           in PNL_SHEET_KEYS for r in C.active_enrollments()) and week_due(state):
        state["sheet_tried"] = time.time()
        _save(state)
        start_apex_check(log=log, what="--week")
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


def start_apex_check(log=print, what: str = "--apex") -> bool:
    """Start `pnl --apex` (or `--week`) detached, nothing on screen. The tick
    goes on."""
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
        out.write("\n[%s] %s\n"
                  % (dt.datetime.now().isoformat(timespec="seconds"), what))
        out.flush()
        subprocess.Popen([sys.executable, "-u", "-m",
                          "automations.icd_alerts.pnl", what],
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
                           stuck=None, job=None) -> int:
    """run_apex_check (or `job`) with a watchdog: past max_s, `stuck` ends
    the process."""
    import threading
    t = threading.Timer(max_s, stuck or (lambda: _stuck(log=log)))
    t.daemon = True
    t.start()
    try:
        return (job or run_apex_check)(log=log)
    except (Exception, SystemExit) as e:  # noqa: BLE001 -- said, then raised
        from automations.icd_alerts import relay as R
        for rec in C.active_enrollments():
            if wanted(rec):
                R.report_fault("probe-pnl-apex", "%s: Apex check crashed: %s: %s"
                               % (_owner_name(rec), type(e).__name__, str(e)[:160]),
                               office_key=rec["office_key"], log=log)
        raise
    finally:
        t.cancel()


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="run the DD check now")
    ap.add_argument("--apex", action="store_true",
                    help="run the Apex check now")
    ap.add_argument("--week", action="store_true",
                    help="write this week's PNL to the owner's Google Sheet now")
    a = ap.parse_args(argv)
    if a.week:
        print("filed %d week(s)" % run_apex_check_limited(job=run_week))
        return 0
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
