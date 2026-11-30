"""The ledger's memory: a local JSON file (so a Google outage loses nothing)
and two tabs in the Vantura Master Sales Board workbook.

  'Ad Ledger'  one row per posting -- lifetime numbers, straight from Indeed
  'Ad Daily'   one row per posting per day

KEY (column A of both): "title|zip|posted|account", title and account
squeezed to lower-case letters and digits -- e.g.
"verizonsalesrepresentative|76065|2026-11-27|peaksalesstrategies". A sheet
formula rebuilds it from a row of 'carlos' live ads':
  LOWER(REGEXREPLACE(F,"[^A-Za-z0-9]",""))&"|"&REGEXEXTRACT(I,"\\d{5}$")&"|"&TEXT(INT(B),"yyyy-mm-dd")&"|"&LOWER(REGEXREPLACE(D,"[^A-Za-z0-9]",""))
so the tracker and the board join on it whatever the title's spacing or
dashes. (The tracker's account names are the Octo profile titles, with
ACCOUNT_ALIASES applied -- a tracker row whose account is spelled another way
simply shows no Ad Spend, which is visible; a shared key would be silent.) A repost has a new posted date, so it is a different key: versions
never collide. Postings that never ran (no impressions, no applies, no
spend) are left out.

FUNNEL COLUMNS on 'Ad Ledger' come from 'SL History' (since_live.py's daily
snapshot of the Source Report, keyed title + city + posting date): the
newest snapshot of that posting -- but never one taken on or after the day a
later version of the same ad went up, because until 2026-11-11 a reposted
family's window ran from its OLDEST posting and mixed the versions. So a
replaced version's funnel is "as of the day before its repost" (the column
says which day); bookings that landed later are not in it yet.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Dict, List, Optional

# Carlos 2026-11-29: "move everything to my Vantura master sales board sheet,
# where I do everything else" -- the ledger tabs live THERE, next to the
# live-ads tracker and his Ad Sales Board. The funnel snapshot ('SL History')
# is still written to the recruiting hub by since_live.py, so it is read there.
BOOK_ID = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"        # Vantura Master Sales Board
HUB_ID = "111Bmxx1JvT1UFXaLin7gPH53149WBZhMe0r7CHirHbA"         # Alphalete Org Applicant Tracker (hub)
LEDGER_TAB = "Ad Ledger"
DAILY_TAB = "Ad Daily"
ACCOUNT_ALIASES = {"New Ascendra": "Ascendra", "VividReach - Active": "VividReach"}

LEDGER_HEAD = ["Key", "Indeed Account", "Ad Title", "City", "Zip", "Posted", "Status", "Plan",
               "Daily Budget", "Applicants (Indeed)", "Impressions", "Clicks", "Apply Starts",
               "Applies", "Spend", "Cost / Apply", "First Day", "Last Activity", "Days With Spend",
               "Job Key", "Updated",
               "Sent to CL", "FR Booked", "FR Showed", "SR Booked", "SR Showed", "Trn Booked",
               "Trn Showed", "Funnel As Of", "Cost / 2nd Booked", "Cost / New Start Booked",
               "New Starts / 100 Applicants", "Score", "2nd Round Score"]
SL_HISTORY_TAB = "SL History"       # Snapshot | Ad Title | City | Posted | Apps | Removed | Sent to CL | FR B | FR S | SR B | SR S | Trn B | Trn S
DAILY_HEAD = ["Key", "Date", "Indeed Account", "Ad Title", "City", "Zip", "Impressions", "Clicks",
              "Apply Starts", "Applies", "Spend", "Job Key"]
DAY_FIELDS = ("impressions", "clicks", "apply_starts", "applies", "spend")
# THE SCORE (Carlos 2026-11-29: "come up with some math to determine how we
# decide which one's the best-performing one"): what it costs this ad to get
# ONE new start to show up = spend / (applies x the chance an applicant becomes
# a new start who shows). The chance is the ad's own rate at each of the seven
# funnel steps multiplied together, each step steadied by SCORE_K people at
# the office's pooled rate so one lucky hire cannot crown a small ad. Views,
# clicks and started applications need no weight of their own: Indeed charges
# for them, so they are already inside the spend. Lower is better.
SCORE_STEPS = (("cl", "apps"), ("frb", "cl"), ("frs", "frb"), ("srb", "frs"),
               ("srs", "srb"), ("tb", "srs"), ("ts", "tb"))
SCORE_K = 10
# THE 2ND ROUND SCORE (Carlos 2026-11-30: "lets add in a 2nd round booked
# score"): the same math stopped at the fourth step -- what it costs this ad
# to get ONE second round booked. It moves weeks sooner than the Score (a
# second round is booked days after the apply, a start shows weeks after) and
# rests on far more people, so it is the early read on a newer ad.
SR_STEPS = SCORE_STEPS[:4]
SCORE_MIN_APPLIES = 20              # fewer than this is not a sample
SCORE_MIN_DAYS = 7                  # a newer ad's applicants have not had time to be interviewed
SHOW_FROM = "2026-10-01"            # Carlos 2026-11-30: "october - today" (was 10-17, the first postings on his
                                    # tracker). Same day as run.LEDGER_START, so every posting shown has its whole
                                    # life read; older ones stay in the local file


def root() -> Path:
    return Path(__file__).resolve().parents[2]


def path(office_id) -> Path:
    return root() / "output" / "ad_ledger" / ("office_%s.json" % office_id)


def load(office_id) -> Dict:
    try:
        st = json.loads(path(office_id).read_text())
    except (OSError, ValueError):
        st = {}
    for k in ("postings", "daily", "days_done"):
        st.setdefault(k, {})
    st.setdefault("runs", [])
    return st


def save(office_id, st: Dict) -> None:
    p = path(office_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=0, sort_keys=True))
    os.replace(tmp, p)


def account_name(profile_title: str) -> str:
    return ACCOUNT_ALIASES.get(profile_title, profile_title)


def squeeze(title) -> str:
    return re.sub(r"[^a-z0-9]", "", str(title or "").lower())


def key_of(p: Dict) -> str:
    """title|zip|posted|account, title and account squeezed. The account is in
    it because two accounts DID post the same ad in the same zip on the same
    day (Pinnacle and Iron, Dallas 75217, 2026-10-20) and one key would have
    handed the tracker the wrong account's spend."""
    return "%s|%s|%s|%s" % (squeeze(p.get("title")), p.get("zip") or p.get("city") or "",
                            p.get("posted") or "", squeeze(p.get("account")))


def ran(p: Dict) -> bool:
    life = p.get("life") or {}
    return bool(life.get("impressions") or life.get("applies") or life.get("spend") or p.get("applicants"))


def merge_account(st: Dict, account: str, jobs: List[Dict], wide: List[Dict],
                  days: Dict[str, List[Dict]], today: dt.date, final_before: dt.date) -> None:
    """Fold one account's reads into the state. `days` = {iso day: report rows};
    days before `final_before` are marked done (a later run skips them)."""
    posts = st["postings"]
    for j in jobs or []:
        p = posts.setdefault(j["id"], {})
        p.update({k: j[k] for k in ("title", "location", "zip", "posted", "status", "plan",
                                    "budget", "applicants") if j.get(k) not in (None, "")})
        p["account"] = account
        p["listed"] = today.isoformat()
    for r in wide or []:
        p = posts.setdefault(r["id"], {})
        p.setdefault("account", account)
        p.setdefault("title", r.get("title") or "")
        p.setdefault("posted", r.get("created") or "")
        for k in ("job_key", "city", "created", "report_status"):
            if r.get(k):
                p[k] = r[k]
        p["life"] = {k: r.get(k) or 0 for k in DAY_FIELDS}
        p["life"]["last_activity"] = r.get("last_activity") or ""
        p["life"]["as_of"] = today.isoformat()
    done = set(st["days_done"].get(account) or [])
    for iso, rows in (days or {}).items():
        slot = st["daily"].setdefault(iso, {})
        mine = {r["id"] for r in rows}
        for jid in [j for j in slot if posts.get(j, {}).get("account") == account and j not in mine]:
            del slot[jid]                       # a re-read replaces the account's day
        for r in rows:
            vals = [r.get(k) or 0 for k in DAY_FIELDS]
            if any(vals):
                slot[r["id"]] = vals
                p = posts.setdefault(r["id"], {"account": account, "title": r.get("title") or "",
                                               "posted": r.get("created") or ""})
                if r.get("city") and not p.get("city"):
                    p["city"] = r["city"]
        if dt.date.fromisoformat(iso) < final_before:
            done.add(iso)
    st["days_done"][account] = sorted(done)


def _city(p: Dict) -> str:
    loc = p.get("location") or ""
    return loc.split(",")[0] if loc else (p.get("city") or "")


def next_versions(posts: Dict) -> Dict:
    """{(squeezed title, city, posted): the posted date of the NEXT posting of
    that title in that city} -- from Indeed's own list of postings, which
    knows about a repost the day it happens (SL History learns a day later)."""
    fam: Dict = {}
    for p in posts.values():
        if ran(p) and p.get("posted"):
            fam.setdefault((squeeze(p.get("title")), _city(p).lower()), set()).add(p["posted"])
    out = {}
    for (t, c), dates in fam.items():
        order = sorted(dates)
        for a, b in zip(order, order[1:]):
            out[(t, c, a)] = b
    return out


def funnel_by_posting(history_rows: List[List[str]], nxt_known: Optional[Dict] = None) -> Dict:
    """{(squeezed title, city, posted): {"as_of", "cl", "frb", "frs", "srb", "srs", "tb", "ts"}}
    off 'SL History' -- each posting's newest snapshot taken BEFORE the next
    version of the same title + city went up (see the module note). The next
    version's date is the earlier of what SL History shows and what the
    ledger knows (`nxt_known`, from next_versions)."""
    snaps: Dict = {}
    for r in history_rows or []:
        r = list(r) + [""] * (13 - len(r))
        if not re.match(r"\d{4}-\d\d-\d\d$", r[0].strip()) or not r[1].strip():
            continue
        fam = (squeeze(r[1]), r[2].split(",")[0].strip().lower())
        snaps.setdefault(fam, {}).setdefault(r[3].strip()[:10], {})[r[0].strip()] = r
    out: Dict = {}
    for fam, versions in snaps.items():
        order = sorted(versions)
        for i, posted in enumerate(order):
            nxt = order[i + 1] if i + 1 < len(order) else "9999-99-99"
            nxt = min(nxt, (nxt_known or {}).get((fam[0], fam[1], posted)) or "9999-99-99")
            days = sorted(d for d in versions[posted] if d < nxt)
            if not days:
                continue
            r = versions[posted][days[-1]]
            n = lambda x: int(x) if str(x).strip().lstrip("-").isdigit() else 0   # noqa: E731
            out[(fam[0], fam[1], posted)] = {"as_of": days[-1], "apps": n(r[4]), "cl": n(r[6]), "frb": n(r[7]), "frs": n(r[8]),
                                             "srb": n(r[9]), "srs": n(r[10]), "tb": n(r[11]), "ts": n(r[12])}
    return out


def scores(items: List[Dict], today: dt.date) -> Dict:
    """{id: (new starts per 100 applicants, score, 2nd round score)} for the
    postings that can be scored. items: {"id", "f" (a funnel_by_posting dict), "applies", "spend",
    "posted"}. The pooled rates come from every item with a funnel; a posting
    is scored once it has SCORE_MIN_APPLIES applies and SCORE_MIN_DAYS days."""
    have = [i for i in items if i.get("f") and i["f"].get("apps")]
    tot = {k: sum(i["f"].get(k) or 0 for i in have) for k in ("apps", "cl", "frb", "frs", "srb", "srs", "tb", "ts")}
    pool = {s: (min(1.0, tot[s] / tot[d]) if tot[d] else 0.0) for s, d in SCORE_STEPS}
    out = {}
    for i in have:
        try:
            age = (today - dt.date.fromisoformat(str(i.get("posted"))[:10])).days
        except ValueError:
            continue
        if (i.get("applies") or 0) < SCORE_MIN_APPLIES or age < SCORE_MIN_DAYS:
            continue
        p, p2 = 1.0, 0.0
        for s, d in SCORE_STEPS:
            done, tried = i["f"].get(s) or 0, i["f"].get(d) or 0
            p *= (min(done, tried) + SCORE_K * pool[s]) / (tried + SCORE_K)
            if (s, d) == SR_STEPS[-1]:
                p2 = p                              # the chance an applicant books a second round
        if p > 0 and i.get("spend"):
            out[i["id"]] = (round(100 * p, 2), round(i["spend"] / (i["applies"] * p), 2),
                            round(i["spend"] / (i["applies"] * p2), 2) if p2 > 0 else "")
    return out


def tables(st: Dict, now: dt.datetime, funnel: Optional[Dict] = None):
    """(ledger rows, daily rows) ready for the sheet, newest first."""
    posts = st["postings"]
    per: Dict[str, Dict] = {}
    for iso, slot in st["daily"].items():
        for jid, v in slot.items():
            a = per.setdefault(jid, {"first": iso, "last": iso, "spend_days": 0})
            a["first"], a["last"] = min(a["first"], iso), max(a["last"], iso)
            a["spend_days"] += 1 if v[4] else 0
    stamp = now.strftime("%Y-%m-%d %H:%M")
    # 'SL History' knows title + city + posted date, not the account. When two
    # accounts share all three, the funnel goes to the posting with the most
    # applies and the other's funnel cells stay blank (never shown twice).
    fkey = lambda p: (squeeze(p.get("title")), _city(p).lower(), p.get("posted") or "")   # noqa: E731
    owner: Dict = {}
    for jid, p in posts.items():
        if ran(p) and (p.get("posted") or "") >= SHOW_FROM:
            n = (p.get("life") or {}).get("applies") or p.get("applicants") or 0
            if fkey(p) not in owner or n > owner[fkey(p)][0]:
                owner[fkey(p)] = (n, jid)
    mine = lambda jid, p: (funnel or {}).get(fkey(p)) if owner.get(fkey(p), (0, ""))[1] == jid else None   # noqa: E731
    sc = scores([{"id": jid, "f": mine(jid, p), "applies": (p.get("life") or {}).get("applies") or 0,
                  "spend": (p.get("life") or {}).get("spend") or 0, "posted": p.get("posted")}
                 for jid, p in posts.items() if ran(p) and (p.get("posted") or "") >= SHOW_FROM], now.date())
    ledger = []
    for jid, p in posts.items():
        if not ran(p) or (p.get("posted") or "") < SHOW_FROM:
            continue
        life, a = p.get("life") or {}, per.get(jid, {})
        applies, spend = life.get("applies") or 0, life.get("spend") or 0
        ledger.append([key_of(p), p.get("account") or "", p.get("title") or "", _city(p), p.get("zip") or "",
                       p.get("posted") or "", p.get("status") or p.get("report_status") or "",
                       p.get("plan") or "", p.get("budget") if p.get("budget") is not None else "",
                       p.get("applicants") if p.get("applicants") is not None else "",
                       life.get("impressions") or 0, life.get("clicks") or 0, life.get("apply_starts") or 0,
                       applies, spend, round(spend / applies, 2) if applies else "",
                       a.get("first") or "", life.get("last_activity") or a.get("last") or "",
                       a.get("spend_days") or 0, p.get("job_key") or "", stamp]
                      + _funnel_cells(mine(jid, p), spend) + list(sc.get(jid, ("", "", ""))))
    ledger.sort(key=lambda r: (r[5], r[1], r[2]), reverse=True)
    daily = []
    for iso in sorted(st["daily"], reverse=True):
        rows = []
        for jid, v in st["daily"][iso].items():
            p = posts.get(jid) or {}
            if (p.get("posted") or "") < SHOW_FROM:
                continue
            rows.append([key_of(p), iso, p.get("account") or "", p.get("title") or "", _city(p),
                         p.get("zip") or "", v[0], v[1], v[2], v[3], v[4], p.get("job_key") or ""])
        daily.extend(sorted(rows, key=lambda r: (r[2], r[3], r[0])))
    return [LEDGER_HEAD] + ledger, [DAILY_HEAD] + daily


def _funnel_cells(f: Optional[Dict], spend: float) -> List:
    if not f:
        return [""] * 10
    return [f["cl"], f["frb"], f["frs"], f["srb"], f["srs"], f["tb"], f["ts"], f["as_of"],
            round(spend / f["srb"], 2) if f["srb"] and spend else "",
            round(spend / f["tb"], 2) if f["tb"] and spend else ""]


def _col(n: int) -> str:
    """1 -> A, 27 -> AA."""
    out = ""
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def _tab(book, title: str, rows: int, cols: int):
    try:
        return book.worksheet(title)
    except Exception:  # noqa: BLE001 -- gspread's WorksheetNotFound
        ws = book.add_worksheet(title=title, rows=rows, cols=cols)
        book.batch_update({"requests": [{"updateSheetProperties": {
            "properties": {"sheetId": ws.id, "hidden": True,
                           "gridProperties": {"frozenRowCount": 1}},
            "fields": "hidden,gridProperties.frozenRowCount"}}]})
        return ws


def to_sheet(st: Dict, now: dt.datetime, log=print) -> None:
    from automations.recruiting_report.fill import open_by_key
    book = open_by_key(BOOK_ID)
    try:
        funnel = funnel_by_posting(open_by_key(HUB_ID).worksheet(SL_HISTORY_TAB).get_all_values(),
                                   next_versions(st["postings"]))
    except Exception as e:  # noqa: BLE001 -- the Indeed numbers still go up; the funnel next run
        log("  sheet: could not read %s (%s) -- funnel columns left blank this time" % (
            SL_HISTORY_TAB, str(e).split("\n")[0][:80]))
        funnel = {}
    ledger, daily = tables(st, now, funnel)
    for title, values in ((LEDGER_TAB, ledger), (DAILY_TAB, daily)):
        ws = _tab(book, title, max(len(values) + 200, 400), len(values[0]) + 2)
        if ws.row_count < len(values) + 50:
            ws.add_rows(len(values) + 200 - ws.row_count)
        width = len(values[0])
        old = ws.row_count
        ws.update(range_name="A1", values=values, value_input_option="USER_ENTERED")
        if old > len(values):                   # blank whatever an earlier, longer write left
            ws.batch_clear(["A%d:%s%d" % (len(values) + 1, _col(width), old)])
        log("  sheet: %s <- %d rows" % (title, len(values) - 1))
