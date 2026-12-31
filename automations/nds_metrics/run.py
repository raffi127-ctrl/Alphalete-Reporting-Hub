"""NDS Metrics — Carlos's crew on HIS OWN code (RES AT&T OOF, office
11580), the B2B Metrics thread's replacement.

Carlos 2026-10-21: "we should have basically recreated the fib metrics
thread and turned into an NDS metrics thread." Since 2026-10-19 the crew
sells under CARLOS's own Ownerville office / RES AT&T OOF campaign
("NDS"); Raf's login is retired for them (callouts README). This module
is nds_metrics retargeted (that one — Raf's data — is retired):

  * Tableau leg: the NDS-SN (RES-ATT-OOF) ORDERLOG (the view Khalil's
    activation board pulls), Owner & Office = CARLOS HIDALGO, long-format
    measure rows collapsed, then the crew roster as a safety filter.
  * SaraPlus leg: CARLOS'S OWN login on Lucy 2 (sp_order_log.pull_csv,
    Customer Type Both) — the crew's orders live there since 10/19
    (probed 2026-10-21: 27+ crew orders; before 10/19 they sold under
    Raf, so crew-filtered rows HERE are NDS by construction). The old
    Lucy 1 relay (fiber sara_pull) is retired.
  * Pricing: the ATT-D2D-OOF SOW (signed to Carlos's entity) at BASE
    COMP (Tier 3-3) — sow_rates.json beside this file.

Thread: "NDS Metrics — {Month D, YYYY}" in #alphalete-gp-sales, next to
the NDS Knocks/Gaps threads, campaign-first names throughout.

  lucy rerun nds_metrics -- --dm U046G04P5LG        # previews
  lucy rerun nds_metrics -- --post                  # the live thread
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "output" / "nds_metrics"
COMP_GRID_DAYS = (0, 4)        # Mon, Fri: the AT&T comp grid rides along with the 9am order-log DMs
CHANNEL = ("#alphalete-gp-sales", "C07J46MQNUX")
CARLOS = "U046G04P5LG"
LOOKBACK_DAYS = 60
# The crew's NDS SaraPlus logins began Monday 2026-10-20 (Carlos: "we got
# nds logins this monday" — the dealers also carry their migrated pre-NDS
# history back to 9/22, which is not NDS production). Every SaraPlus board
# floors at this date; the Tableau rate/churn boards keep their lookback
# (banding needs it).
NDS_SINCE = dt.date(2026, 10, 19)   # 10/20 until 2026-11-06: Jose Guevara's 10/19 order was paid as NDS Wireless on WE 11.1 and is Smedra's 4th order of that tier week
# SaraPlus only drives boards once it holds this many NDS-era crew orders.
# 2026-10-26: the FIRST call-center entry landed and the Order Log flipped to
# SaraPlus showing that one order while Tableau had the crew's full 17 lines.
# Below this floor every board stays on Tableau (or skips, for the overviews).
SOH_MIN_ORDERS = 5
BUCKETS = ("0-30 Day", "31-60 Day")
_BAND_KEY = {"0-30 Day": "0-30", "31-60 Day": "31-60"}
POSTED = ("posted",)
DEAD = ("canceled", "cancelled", "disconnected")

# ------------------------------------------------------------ sources ----
# Carlos 2026-11-08: "whenever you post the NDS metrics thread ... so I can
# quickly remember and know where the info is coming from"; 2026-11-09: "I
# only want it on the activation reports. You can make it as simple as
# 'Source: Sara' or 'Source: Tableau'." So: the four activation reports carry
# one word, every other section posts bare. Activation Rate by Rep is the
# 60-day Tableau order log; since 2026-12-10 so are both halves of the
# Activation Report + Revenue Overview picture (log_revenue).
SOURCES: Dict[str, str] = {
    "activation_overview": "Tableau",
    "activation_revenue": "Tableau",
    # Carlos 2026-11-27: the two above as one picture.
    "activation_combined": "Tableau",
    "activation_by_rep": "Tableau",
    "activation_by_week": "Sara",
    "activation_by_week_tableau": "Tableau",
    # Carlos 2026-12-14: the same weeks by team (team_activation).
    "activation_by_team": "Tableau",
    # Carlos 2026-12-14: the Activation Report + Revenue Overview by team.
    "team_activation_week": "Tableau",
    # Carlos 2026-12-14: the same, each team's reps (a picture a team).
    "team_rep_activation": "Tableau",
    # Carlos 2026-11-14 (screenshot of the churn boards: "These two should
    # have the source listed"): both compute off the 60-day Tableau D2D
    # order log — churn needs the lookback SaraPlus lacks.
    "churn_rates": "Tableau",
    "churn_by_rep": "Tableau",
    # Carlos 2026-11-14 (the rolloff shot: "What's the source for this
    # report?"): the NDS CHURN tab is built from the same Tableau NDS-SN
    # order-log export (nds_churn, 06:00), reconciled against Smart Circle's
    # churn view before it is written.
    "customer_churn": "Tableau",
}


# Carlos 2026-12-15 ("Tableau is down ... do as many of the reports as possible based off of Sara Plus reporting"):
# the boards a --from-sara run builds off the stand-in order log (sara_orderlog), and the ones only Tableau can draw.
FROM_LOG = {"revenue_board", "team_leaderboard", "office_churn"} | {
    sid for sid, src in SOURCES.items() if src == "Tableau" and sid != "activation_by_week_tableau"}
TABLEAU_ONLY = {"activation_by_week_tableau", "rep_tiers", "top_reps"}
# Carlos's own row of "Owners — Wireless Churn", on a SaraPlus morning only: the rest of the year Lucy 1 posts the
# whole table off Tableau (owner_churn).
SARA_ONLY = {"office_churn"}


def source_for(sid: str) -> Optional[str]:
    from automations.nds_metrics import sara_orderlog
    if sid in FROM_LOG and sara_orderlog.on():
        return "Sara (Tableau is down)"
    return SOURCES.get(sid)


def caption(sid: str, emoji: str, title: str, suffix: str = "") -> str:
    """The Slack comment over a section's picture; an activation report adds
    'Source: Sara' / 'Source: Tableau' on the line under the title."""
    head = f"{emoji} *{title}*{suffix}"
    src = source_for(sid)
    return f"{head}\nSource: {src}" if src else head


# ---------------------------------------------------------------- load ----

def _parse_date(v) -> Optional[dt.date]:
    """Date, tolerating an attached TIME — the alphaletegp dealer's export
    writes 'M/D/YYYY H:MM AM' where the b2b/Raf ones wrote bare dates, and
    the strict parse silently dropped nearly every sale out of the Revenue
    Board's week window (Carlos 2026-10-23: 'only showing one sale on
    monday')."""
    s = str(v or "").strip()
    if not s:
        return None
    head = s.split()[0].split("T")[0]
    for cand in (s, head):
        for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y"):
            try:
                return dt.datetime.strptime(cand, fmt).date()
            except ValueError:
                continue
    return None


def pull(today: dt.date, log=print, days: int = LOOKBACK_DAYS,
         out: Optional[Path] = None, end: Optional[dt.date] = None) -> Path:
    """The NDS-SN (RES-ATT-OOF) ORDERLOG .csv with OUR 60-day window (its
    saved window pins stale — same gotcha as every one of these views).
    `days` = a longer look-back with its own daily cache (owner_churn: the
    90 Day churn bucket reaches 120 days back). `end` = the window's last
    order date when it is not today (owner_churn.pull_nds_long); needs `out`,
    since the day's cached file is always the one that ends today."""
    if end is not None and out is None:
        raise ValueError("pull(end=...) needs its own out file")
    from automations.office_metrics import nds_orderlog as NO
    from automations.shared.tableau_patchright import tableau_session
    start = today - dt.timedelta(days=days)
    tag = "" if days == LOOKBACK_DAYS else f"{days}d_"
    fresh = out is not None              # an explicit file (posted_check): always a new download
    out = out or OUT_DIR / f"nds_orderlog_{tag}{today.isoformat()}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)

    def _looks_like_csv(b: bytes) -> bool:
        """2026-10-22, the first scheduled morning: Tableau returned an
        HTML page that PASSED the old status+size check, got cached, and
        read_crosstab died on it ('field larger than field limit') on every
        retry. A real export's head has no '<html' and carries a Rep
        column."""
        head = b[:4000].decode("utf-8-sig", errors="replace")
        low = head.lower()
        first = head.splitlines()[0] if head else ""
        # 'rep in head' was useless — every Tableau HTML page says 'report'.
        # A real export's FIRST LINE is a comma-separated header.
        return ("<html" not in low and "<!doctype" not in low
                and first.count(",") >= 5)
    # Tableau down (2026-12-15): the day's file may be the SaraPlus stand-in. Only a --from-sara run reads it; anyone
    # else asks Tableau again, and the stand-in stays until Tableau answers.
    from automations.nds_metrics import sara_orderlog
    standin = not fresh and days == LOOKBACK_DAYS and sara_orderlog.is_standin(today)
    if not fresh and days == LOOKBACK_DAYS and sara_orderlog.on():
        if not standin:
            raise RuntimeError("--from-sara: no SaraPlus stand-in for today (sara_orderlog.build)")
        return out
    if not fresh and not standin and out.exists() and out.stat().st_size > 500 \
            and _looks_like_csv(out.read_bytes()):
        log(f"[nds] reusing today's pull ({out.stat().st_size:,} bytes)")
        return _sara_filled(out, today, log) if days == LOOKBACK_DAYS else out
    if out.exists() and not standin:
        out.unlink()                      # a cached bad download must die
    url = NO._orderlog_url(start, end or today)
    last = ""
    for attempt in (1, 2, 3):
        with tableau_session(verbose=False) as page:
            try:
                r = page.context.request.get(url, timeout=300_000)
                body = r.body() or b""
            except Exception as e:  # noqa: BLE001 -- a dropped connection is a failed try, not the end
                # first line only: the rest is the call log, login cookie and all
                last = f"{type(e).__name__}: {(str(e).splitlines() or [''])[0][:160]}"
                log(f"[nds] OL csv dropped ({last}) (try {attempt}/3)")
                continue
            ok = r.status == 200 and len(body) >= 500 \
                and _looks_like_csv(body)
            log(f"[nds] OL csv status={r.status} bytes={len(body):,} "
                f"valid={ok} (try {attempt}/3)")
            if ok:
                # SCI's 12/1/26 Order Log layout -> old names too (no-op otherwise).
                from automations.shared import order_log_columns as _olc
                out.write_bytes(_olc.translate_bytes(body)[0])
                if standin:
                    sara_orderlog.clear(today)
                    log("[nds] Tableau is back: today's SaraPlus stand-in replaced by its own export")
                return _sara_filled(out, today, log) if (days == LOOKBACK_DAYS and not fresh) else out
            last = (f"status={r.status} bytes={len(body)} "
                    f"csv-like={_looks_like_csv(body)}")
            log("[nds] body head: "
                + body[:150].decode("utf-8-sig", "replace")
                      .replace("\n", " ")[:150])
    raise RuntimeError(f"NDS ORDERLOG export failed after 3 tries: {last}")


def refresh(today: dt.date, log=print) -> Path:
    """Today's export pulled AGAIN and put in place of this morning's, the raw
    copy with it -- for a day SCI corrects the order log after the morning
    pull (12/10/2026: AT&T's activation dates, missing since 12/3, came back
    between the 11:03 and the 15:26 pull). The new file is down and checked
    (pull's own test) before the old one goes. -> the day's file."""
    from automations.nds_metrics import sara_fill
    day = OUT_DIR / f"nds_orderlog_{today.isoformat()}.csv"
    new = pull(today, log=log,
               out=OUT_DIR / f"nds_orderlog_refresh_{today.isoformat()}_{dt.datetime.now():%H%M}.csv")
    raw = sara_fill.raw_path(day)
    if raw.exists():
        raw.unlink()
    new.replace(day)
    log(f"[nds] {day.name} replaced by a fresh pull ({day.stat().st_size:,} bytes)")
    return _sara_filled(day, today, log)


def _sara_filled(out: Path, today: dt.date, log=print) -> Path:
    """AT&T's posting froze after 12/4/2026: fill the day's export from
    SaraPlus once, for every reader (sara_fill). A fill problem never costs
    the day's export."""
    try:
        from automations.nds_metrics import sara_fill
        sara_fill.fill_file(out, today, log=log)
    except Exception as e:  # noqa: BLE001
        log(f"[nds] SaraPlus fill skipped ({type(e).__name__}: {str(e)[:160]}) -- Tableau's lines as they are")
    return out


class Cols:
    """Tolerant column lookup — the crosstab reshapes; names, not indices."""

    def __init__(self, header: List[str]):
        self.header = [str(h or "").strip() for h in header]
        self._norm = [" ".join(h.lower().split()) for h in self.header]

    def find(self, *cands) -> Optional[int]:
        for c in cands:
            c = " ".join(c.lower().split())
            if c in self._norm:
                return self._norm.index(c)
        for c in cands:
            c = " ".join(c.lower().split())
            hits = [i for i, h in enumerate(self._norm) if c in h]
            if hits:
                # The tightest header wins (2026-11-15: the mini's pull of the
                # view carried a new 'Order date to Install Date Days' field,
                # and 'order date' landed on it instead of 'sp.Order Date
                # (copy)' -- an EMPTY column, every board blank).
                return min(hits, key=lambda i: len(self._norm[i]))
        return None

    def need(self, label, *cands) -> int:
        i = self.find(*cands)
        if i is None:
            raise RuntimeError(f"ndser log: no {label} column in "
                               f"{self.header}")
        return i


def crew_names(log=print) -> list:
    """Who counts as Carlos's crew on every NDS board: the hand-kept
    GUEST_REPS roster (the fiber-era list), Carlos himself, AND every rep
    on the Vantura 'NDS Sales Board'. Carlos 2026-11-03: "its only showing
    two people on the board that makes no sense" -- the Revenue Board (and
    every other crew-filtered section) had silently dropped each rep who
    joined after the roster was written on 9/25 (Annett, Elisa, Nathaly,
    Brianna, Esmeralda, Cinthya, Yahir, Eric, Valerie, Jorge Hernandez,
    Ruby ...). The board is the roster Carlos actually keeps; when it
    cannot be read the static list stands alone and the log says so."""
    from automations.total_knocks import guests
    names = list(guests.roster("Rafael Hidalgo", "Carlos Hidalgo")) + ["Carlos Hidalgo"]
    try:
        from automations.vantura_slack_sales.run import (NAME_COL, _cell,
                                                         board_grid,
                                                         campaign_rows)
        _ws, g = board_grid("B2B")
        board = [_cell(g, r, NAME_COL).strip()
                 for r in campaign_rows(g, "B2B").values()]
        board = [n for n in board if n]
        log(f"[nds] crew = {len(names)} roster name(s) + {len(board)} rep(s) "
            f"on the NDS Sales Board")
        names += board
    except Exception as e:  # noqa: BLE001 -- a board read never sinks the run
        log(f"[nds] NDS Sales Board roster unreadable ({type(e).__name__}: "
            f"{str(e)[:80]}) -- static roster only")
    seen, out = set(), []
    for n in names:
        k = " ".join(guests._tokens(n))
        if k and k not in seen:
            seen.add(k)
            out.append(n)
    return out


def load_crew(path: Path, log=print):
    """-> (Cols, crew rows). Owner & Office = CARLOS HIDALGO, the export's
    long-format measure rows collapsed to one per line (every count doubled
    on the NDS-SN export — probed on Khalil's board 2026-10-05), then the
    crew roster as a safety filter against stragglers on his owner."""
    import csv as _csvmod
    _csvmod.field_size_limit(10_000_000)   # a giant Notes-ish cell must not
    # kill the parse (2026-10-22). Parse with nds_orderlog's own comma
    # reader — the commission crosstab reader SNIFFS the delimiter and a
    # tab inside that giant cell flipped it to tab, turning every row into
    # one cell ('Rep' header unfindable, StopIteration).
    from automations.office_metrics import nds_orderlog as NO
    from automations.total_knocks import guests
    rows = NO._read_csv(path)
    hdr_i = next(i for i, r in enumerate(rows)
                 if any(str(c).strip().lower() == "rep" for c in r))
    cols = Cols(rows[hdr_i])
    data = rows[hdr_i + 1:]
    i_owner = cols.need("owner", "owner name", "owner & office", "owner")
    i_rep = cols.need("rep", "rep")
    i_mn = cols.find("measure names")
    if i_mn is not None:
        measures = sorted({str(r[i_mn]).strip() for r in data
                           if len(r) > i_mn})
        keep = next((m for m in measures if "unit count" in m.lower()),
                    measures[0] if measures else "")
        before = len(data)
        data = [r for r in data
                if len(r) > i_mn and str(r[i_mn]).strip() == keep]
        log(f"[nds] long-format export: kept measure {keep!r} "
            f"({before} -> {len(data)})")
    mine = [r for r in data if len(r) > i_owner
            and "CARLOS" in str(r[i_owner]).upper()
            and "HIDALGO" in str(r[i_owner]).upper()]
    # Carlos sells too (2026-10-26: "i dont see my sale in the order log" —
    # the guest roster is the reps UNDER him and leaves him out, so his own
    # lines were filtered off every board).
    crew_toks = [guests._tokens(n) for n in crew_names(log)]

    def _is_crew(name: str) -> bool:
        t = guests._tokens(name)
        return any(guests._subseq(ct, t) or guests._subseq(t, ct)
                   for ct in crew_toks)

    crew = [r for r in mine
            if len(r) > i_rep and _is_crew(str(r[i_rep]).strip())]
    dropped = len(mine) - len(crew)
    log(f"[nds] {len(data)} line(s) -> carlos {len(mine)} -> crew "
        f"{len(crew)}" + (f" ({dropped} non-crew on his owner)" if dropped
                          else ""))
    if dropped:
        import collections as _coll2
        gone = _coll2.Counter(str(r[i_rep]).strip() for r in mine
                              if len(r) > i_rep
                              and not _is_crew(str(r[i_rep]).strip()))
        log("[nds] non-crew on his owner (dropped): "
            + ", ".join(f"{k}={v}" for k, v in gone.most_common(15)))
    # Every line on his owner, unfiltered -- the Revenue Board prices these
    # (Carlos 2026-11-03: "if you ever see a sale from someone not on the
    # list you still want to add it for the revenue board"), and since
    # 2026-12-17 the activation boards count them (everyones_lines).
    cols.owner_lines = list(mine)
    cols.on_list = _is_crew               # who gets a row of their own there
    if not crew and mine:
        log(f"[nds] crew filter matched NOBODY -- using all {len(mine)} "
            f"line(s) on his owner")
        crew, cols.on_list = list(mine), None
    if not crew:
        raise RuntimeError("nds log: ZERO crew lines — check the window / "
                           "owner spelling before posting anything")
    return cols, crew


def _src(text: str) -> str:
    """A picture's source words: SaraPlus on a --from-sara run."""
    from automations.nds_metrics import sara_orderlog
    return sara_orderlog.words(text)


def _c(cols: Cols, r, i: Optional[int]) -> str:
    return (str(r[i]).strip() if i is not None and len(r) > i and r[i]
            else "")


# ---------------------------------------------------------------- boards --

NDS_SARA_CREDS = (Path.home() / ".config" / "recruiting-report"
                  / "saraplus-creds-nds.json")
NDS_SARA_PROFILE = (REPO_ROOT / "automations" / "uploaded"
                    / ".saraplus_nds_profile")


def wait_for_profile(limit_s: int = 420, log=print) -> bool:
    """From 10am the live sales text checks SaraPlus every 2 minutes on this same Chrome profile (sale_revenue, about
    a minute each), and a profile opens only once: wait for it to let go. -> False when it never did."""
    from automations.nds_metrics.sale_revenue import profile_busy
    t0 = time.time()
    while profile_busy(NDS_SARA_PROFILE):
        if time.time() - t0 > limit_s:
            log(f"[nds] the SaraPlus profile is still open in another job after {limit_s}s -- trying anyway")
            return False
        time.sleep(3)
    if time.time() - t0 > 3:
        log(f"[nds] waited {time.time() - t0:.0f}s for the SaraPlus profile")
    return True


def _pull_nds_soh(start: dt.date, end: dt.date, log=print) -> bytes:
    """Sales Order History off the NDS DEALER's SaraPlus (alphaletegp —
    Carlos 2026-10-22: 'you should have the new saraplus info'; the crew's
    orders re-homed there and the b2batt export went to zero overnight).
    Own creds file + own Chrome profile under automations/uploaded so
    chrome_guard protects it; the b2b and Raf dealers' profiles are never
    touched. Panel found by TEXT (fiber sara_pull's dealer-agnostic
    opener), not the b2b dealer's captured tab index."""
    import json as _json
    from patchright.sync_api import sync_playwright
    from automations.fiber_metrics.sara_pull import _open_soh_panel
    from automations.rc_contact_sync import config as RC
    from automations.rc_contact_sync import sara
    from automations.rc_contact_sync.status_probe import _export_csv
    cr = _json.loads(NDS_SARA_CREDS.read_text())
    NDS_SARA_PROFILE.mkdir(parents=True, exist_ok=True)
    wait_for_profile(log=log)
    with sync_playwright() as p:
        # rc sara.login, not login_healing: it CLEARS the emailed-passcode
        # wall (first login hit SaraPasscodeWall 2026-10-22) by reading the
        # code from the reporting inbox — which works once alphaletegp
        # auto-forwards security.info@saraplus.com there, the same forward
        # the B2B account has (verify_code's own documented path).
        ctx = p.chromium.launch_persistent_context(
            str(NDS_SARA_PROFILE), headless=True, args=["--disable-sync"],
            viewport={"width": 1600, "height": 1000})
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        # 2026-10-24: SaraPlus mails this login's passcode to alphaletegp's
        # OWN inbox (picker: 'alph...@gmail.com'), and no forward to the
        # reporting inbox exists -- every pull since 10/22 died here
        # (CodeNotFound). vantura_nds_sara.config.code_inbox() is that
        # inbox once its app password is on this box
        # (gmail-app-password-alphaletegp); None keeps the default.
        from automations.vantura_nds_sara import config as _NDS_CFG
        _inbox = _NDS_CFG.code_inbox()
        log("[nds] " + _NDS_CFG.code_inbox_status())
        base = sara.login(page, cr["email"], cr["password"], log=log,
                          code_inbox=_inbox)
        try:
            log(f"[nds] saraplus (nds dealer): logged in as {cr['email']}")
            page.goto(base + RC.HUB_PATH, wait_until="networkidle",
                      timeout=RC.NAV_TIMEOUT_MS)
            _open_soh_panel(page, log=log)
            sara._set_telerik_date(page, RC.FIELD_START, start)
            sara._set_telerik_date(page, RC.FIELD_END, end)
            try:
                sara._set_customer_type(page, RC.CUSTOMER_TYPE_BOTH, log=log)
                sara._set_telerik_date(page, RC.FIELD_START, start)
                sara._set_telerik_date(page, RC.FIELD_END, end)
            except Exception as e:  # noqa: BLE001 — dealer may lack it
                log(f"[nds] no Customer Type control ({e}) — dealer default")
            sara._submit(page, log=log)
            data = _export_csv(page, log)
            if not data or len(data) < 200:
                raise RuntimeError("NDS SOH export came back empty")
            try:
                _grid_protect(page, end, log=log)
            except Exception as e:  # noqa: BLE001 -- the sidecar never sinks the export
                log(f"[nds] protect grid read failed ({type(e).__name__}: "
                    f"{str(e)[:120]}) -- no protection sidecar today")
            return data
        finally:
            ctx.close()


def _grid_protect(page, today: dt.date, log=print) -> Path:
    """The Protection columns the on-screen Sales Order History grid carries
    and the CSV export leaves out: 'Protection Plans Sold', 'Protection Plan',
    'Plan Status' per order (Carlos 2026-11-06: "protect add ons should be on
    sara plus somewhere look again" -- the T&C probe's header dump showed them
    at [107] / [133] / [134]; the export has 97 of the grid's 142 columns).
    Pages through the grid that is already on screen after the export and
    writes OUT_DIR/nds_protect_<date>.json for line_revenue."""
    import json as _json
    from automations.nds_tnc_check.run import _next_page, _read_grid_raw
    want = {"order id": "order_id", "customer name": "customer",
            "protection plans sold": "sold", "protection plan": "plan",
            "plan status": "status", "wireless status": "wireless_status",
            "wireless active date": "active", "user name": "rep"}
    orders: dict = {}
    pages = 0
    while pages < 40:
        hdr, rows = _read_grid_raw(page)
        low = [" ".join(str(h).lower().split()) for h in hdr]
        ix = {k: low.index(h) for h, k in want.items() if h in low}
        if "order_id" not in ix:
            raise RuntimeError("grid has no Order ID column: "
                               + ", ".join(h for h in hdr if h)[:300])
        if pages == 0:
            missing = [h for h in ("protection plans sold", "protection plan", "plan status")
                       if h not in low]
            if missing:
                log(f"[nds] protect grid: columns missing on this dealer: {missing}")
        for r in rows:
            oid = r[ix["order_id"]].strip() if len(r) > ix["order_id"] else ""
            if not oid:
                continue
            orders[oid] = {k: (r[i].strip() if len(r) > i else "")
                           for k, i in ix.items() if k != "order_id"}
        pages += 1
        if not _next_page(page):
            break
    out = OUT_DIR / f"nds_protect_{today.isoformat()}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    with_plans = sum(1 for o in orders.values()
                     if (o.get("sold") or "0").strip() not in ("", "0", "0.0"))
    out.write_text(_json.dumps({"pulled": dt.datetime.now().isoformat(timespec="seconds"),
                                "pages": pages, "orders": orders}))
    log(f"[nds] protect grid: {len(orders)} order(s) over {pages} page(s), "
        f"{with_plans} with a protection plan -> {out.name}")
    return out


_SOH_MEMO: list = []
_SOH_EVERYONE: list = []           # [every rep's orders], set by load_soh


def load_soh_everyone(log=print):
    """load_soh with every rep of the office on it, not only the Sales Board's
    roster -- for the money boards that stand next to the deposit."""
    soh = load_soh(log=log)
    if not soh or not _SOH_EVERYONE:
        return soh
    ix, crew, pulled_at = soh
    every = _SOH_EVERYONE[0]
    if len(every) > len(crew):
        names = sorted({_soh_cell(ix, r, "User Name") for r in every} - {_soh_cell(ix, r, "User Name") for r in crew})
        log(f"[nds] SOH: +{len(every) - len(crew)} order(s) from rep(s) off the roster, kept: {', '.join(names)}")
    return ix, every, pulled_at


def load_soh(log=print):
    """The NDS DEALER's SaraPlus Sales Order History (_pull_nds_soh),
    crew-filtered. The crew's
    rows here ARE the NDS orders: before 10/19 they sold under Raf, so his
    own SOH carries only their NDS work. One pull a day, cached. -> (ix,
    crew_orders, pulled_at) or None (a failed pull skips the SaraPlus
    boards honestly rather than faking them from Tableau)."""
    if _SOH_MEMO:
        return _SOH_MEMO[0]
    import csv as _csv
    import io
    from automations.total_knocks import guests
    today = dt.date.today()
    cache = OUT_DIR / f"nds_soh_{today.isoformat()}.csv"
    try:
        if not (cache.exists() and cache.stat().st_size > 500):
            # BOTH dealers, merged (Carlos 2026-10-23: the new alphaletegp
            # dealer held only September crew orders + one current one — the
            # transition is mid-flight and current orders still land on the
            # b2batt account the callouts' credit checks read). Dedupe by
            # Order ID; either pull failing alone never empties the board.
            import csv as _mcsv
            import io as _mio
            start = today - dt.timedelta(days=31)
            parts = []
            # Carlos 2026-10-27: "carhi1816 is my b2b logins. we don't
            # need to use it for anything anymore" — the b2batt leg is
            # RETIRED. alphaletegp is the only NDS dealer (probe that day:
            # its one recent crew order was 10/19, pre-NDS).
            try:
                parts.append(("nds", _pull_nds_soh(start, today, log=log)))
            except Exception as e:  # noqa: BLE001
                log(f"[nds] nds-dealer pull blocked ({type(e).__name__})")
            if not parts:
                raise RuntimeError("the NDS dealer SOH pull failed")
            # The dealers' SOH grids are configured differently: the
            # alphaletegp export has no Customer Name / Wireless Order # /
            # Wireless Acct # columns at all (seen 2026-10-27, 100 cols),
            # while b2batt's carries them. The merge projects onto the
            # RICHEST header — the one with Customer Name — so the wrap-up
            # pipeline's fields survive; rows from the thinner export just
            # leave those cells blank.
            def _rows_of(blob):
                return list(_mcsv.reader(_mio.StringIO(
                    blob.decode("utf-8-sig", errors="replace"))))
            parts = sorted(
                parts,
                key=lambda nb: ("Customer Name" not in
                                [str(c).strip() for c in
                                 (_rows_of(nb[1])[:1] or [[]])[0]]))
            merged, seen, hdr_row = [], set(), None
            for name, blob in parts:
                rws = _rows_of(blob)
                if not rws:
                    continue
                h = [str(c).strip() for c in rws[0]]
                if hdr_row is None:
                    hdr_row = h
                    merged.append(h)
                hmap = {c: i for i, c in enumerate(h)}
                i_oid = hmap.get("Order ID")
                n_new = 0
                for r in rws[1:]:
                    oid = (str(r[i_oid]).strip()
                           if i_oid is not None and len(r) > i_oid else "")
                    if oid and oid in seen:
                        continue
                    if oid:
                        seen.add(oid)
                    # re-project onto the first header's column order
                    merged.append([r[hmap[c]] if c in hmap
                                   and len(r) > hmap[c] else ""
                                   for c in hdr_row])
                    n_new += 1
                log(f"[nds] SOH merge: {name} contributed {n_new} order(s)")
            out_txt = _mio.StringIO()
            _mcsv.writer(out_txt).writerows(merged)
            data = out_txt.getvalue().encode("utf-8")
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(data)
        pulled_at = dt.datetime.fromtimestamp(cache.stat().st_mtime)
        rows = list(_csv.reader(io.StringIO(
            cache.read_bytes().decode("utf-8-sig", errors="replace"))))
    except Exception as e:  # noqa: BLE001
        log(f"[nds] SaraPlus pull unavailable ({type(e).__name__}: {e})")
        _SOH_MEMO.append(None)
        return None
    hdr = [str(h).strip() for h in rows[0]]
    ix = {h: i for i, h in enumerate(hdr)}
    for need in ("User Name", "Order Date", "Wireless Status",
                 "Wireless Active Date", "Wireless Line Count"):
        if need not in ix:
            log(f"[nds] SOH missing column {need!r}")
            _SOH_MEMO.append(None)
            return None
    # Customer Name is DISPLAY-only here (the aggregate boards don't need
    # it) and the alphaletegp grid doesn't export it yet (2026-10-28) —
    # warn, don't refuse. The wrap-up texter still requires it and stays
    # held until the column is added in the SaraPlus portal.
    if "Customer Name" not in ix:
        log("[nds] SOH has no Customer Name column — order log shows "
            "blank customers until the alphaletegp grid gains it")
    # Carlos sells too (2026-10-26: "i dont see my sale in the order log" —
    # the guest roster is the reps UNDER him and leaves him out, so his own
    # lines were filtered off every board).
    toks = [guests._tokens(n) for n in crew_names(log)]

    def _is_crew(n):
        t = guests._tokens(n)
        return any(guests._subseq(ct, t) or guests._subseq(t, ct)
                   for ct in toks)

    crew = [r for r in rows[1:] if len(r) > ix["User Name"]
            and _is_crew(r[ix["User Name"]].strip())]
    # The same orders with nobody left out (load_soh_everyone). A rep who left
    # the Sales Board still has lines activating and paying: Esmeralda and
    # Elisa were $2,224 of the 12/6 deposit (Carlos 2026-12-10).
    _SOH_EVERYONE[:] = [[r for r in rows[1:] if len(r) > ix["User Name"] and r[ix["User Name"]].strip()
                         and (lambda d: d is not None and d >= NDS_SINCE)(
                             _parse_date(r[ix["Order Date"]]) if len(r) > ix["Order Date"] else None)]]
    pre = len(crew)
    crew = [r for r in crew
            if (lambda d: d is not None and d >= NDS_SINCE)(
                _parse_date(r[ix["Order Date"]])
                if len(r) > ix["Order Date"] else None)]
    if pre != len(crew):
        log(f"[nds] SOH: floored at NDS start {NDS_SINCE} "
            f"({pre} -> {len(crew)} crew order(s))")
    # Who entered the RECENT orders — when this week's sales exist but the
    # crew filter misses them, the names here say why (2026-10-23: the
    # revenue board stuck at one rep while Tableau showed 36 crew lines).
    import collections as _coll
    _recent = _coll.Counter()
    for r in rows[1:]:
        d = (_parse_date(r[ix["Order Date"]])
             if len(r) > ix["Order Date"] else None)
        if d and (dt.date.today() - d).days <= 6 \
                and len(r) > ix["User Name"]:
            _recent[r[ix["User Name"]].strip() or "(blank)"] += 1
    log("[nds] SOH last-7d orders by entry name: "
        + (", ".join(f"{k}={v}" for k, v in _recent.most_common(10))
           or "NONE"))
    log(f"[nds] SOH: {len(rows) - 1} orders, crew {len(crew)}, pulled "
        f"{pulled_at:%m/%d %H:%M}")
    if crew:
        _ds = sorted(d for d in (_parse_date(r[ix["Order Date"]])
                                 for r in crew if len(r) > ix["Order Date"])
                     if d)
        if _ds:
            _wk = sum(1 for d in _ds
                      if (dt.date.today() - d).days <= 6)
            log(f"[nds] SOH crew dates: {_ds[0]}..{_ds[-1]}, "
                f"{_wk} in the last 7 days")
    if not crew:
        # 2026-10-22: the b2batt export came back with ZERO orders and the
        # Order Log + Revenue Board posted EMPTY into the thread. An empty
        # SaraPlus read is never boardable — skip (Tableau fallback where
        # one exists, honest skip where not). Kill the cache ONLY when the
        # export itself was empty (bad pull); when the NDS_SINCE floor is
        # what emptied it, the pull was fine — keep the cache or every
        # section re-pulls both dealers (2026-10-23: 30-min timeout).
        if len(rows) <= 1:
            try:
                cache.unlink()
            except OSError:
                pass
        _SOH_MEMO.append(None)
        return None
    if len(crew) < SOH_MIN_ORDERS:
        log(f"[nds] SOH has {len(crew)} NDS-era order(s) — below the trust "
            f"floor of {SOH_MIN_ORDERS}; boards stay on Tableau")
        _SOH_MEMO.append(None)
        return None
    res = (ix, crew, pulled_at)
    _SOH_MEMO.append(res)
    return res


def _soh_cell(ix, r, col):
    i = ix.get(col)
    return (str(r[i]).strip() if i is not None and len(r) > i and r[i]
            else "")


def build_order_log_soh(ix, crew, today, pulled_at, log=print) -> Path:
    """The crew's ORDERS off Carlos's SaraPlus — near-live, one row per order."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    cols = ["Rep", "Order Date", "Customer", "Phone", "Lines", "BYOD",
            "Wireless Status", "Active Date", "TPV", "City"]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "NDS Order Log (SaraPlus)"
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True)
    rows = sorted(crew, key=lambda r: (_soh_cell(ix, r, "User Name"),
                                       _parse_date(_soh_cell(
                                           ix, r, "Order Date"))
                                       or dt.date.min))
    for r in rows:
        st = _soh_cell(ix, r, "Wireless Status")
        ws.append([
            _soh_cell(ix, r, "User Name"),
            _soh_cell(ix, r, "Order Date"),
            _soh_cell(ix, r, "Customer Name"),
            _soh_cell(ix, r, "Phone"),
            _soh_cell(ix, r, "Wireless Line Count"),
            _soh_cell(ix, r, "BYOD Line Count"),
            st, _soh_cell(ix, r, "Wireless Active Date"),
            _soh_cell(ix, r, "TPV Status"),
            _soh_cell(ix, r, "City"),
        ])
        sl = st.lower()
        fill = ("C6EFCE" if sl == "active"
                else "FFC7CE" if "cancel" in sl or "disconnect" in sl
                else "FFF2CC" if sl else None)
        if fill:
            for cell in ws[ws.max_row]:
                cell.fill = PatternFill("solid", fgColor=fill)
    for col_cells in ws.columns:
        w = max((len(str(c.value or "")) for c in col_cells), default=8)
        ws.column_dimensions[col_cells[0].column_letter].width = min(
            max(w + 2, 9), 34)
    ws.freeze_panes = "A2"
    out = OUT_DIR / "NDS Order Log {}.xlsx".format(
        today.strftime("%m-%d-%Y"))
    wb.save(out)
    log(f"[nds] order log (SARAPLUS, pulled {pulled_at:%H:%M}): "
        f"{len(rows)} order(s)")
    return out


def build_pending_soh(ix, crew, today, pulled_at, log=print):
    """Chase list off Carlos's SaraPlus: no Wireless Active Date, not dead.
    Splits into two images past 20 rows (Carlos's B2B rule) — both returned,
    posted as one message."""
    from automations.box_order_log import pending_png
    from automations.box_order_log import pending as bp
    COLS = ("Customer", "Order Date", "Days Waiting", "Lines", "Status")

    class _Row:
        def __init__(self, cells, status, rep, sale_date, business):
            self.cells, self.status = cells, status
            self.history = ()
            self.rep, self.sale_date = rep, sale_date
            self.fields = {"Rep Name": rep, "Business Name": business}

    rows = []
    for r in crew:
        st = _soh_cell(ix, r, "Wireless Status")
        sl = st.lower()
        if _soh_cell(ix, r, "Wireless Active Date") or sl == "active" \
                or "cancel" in sl or "disconnect" in sl:
            continue
        od = _parse_date(_soh_cell(ix, r, "Order Date"))
        cust = _soh_cell(ix, r, "Customer Name")
        rows.append(_Row((cust,
                          od.strftime("%m/%d/%Y") if od else "",
                          str((today - od).days) if od else "",
                          _soh_cell(ix, r, "Wireless Line Count"),
                          st or "\u2014"),
                         sl, _soh_cell(ix, r, "User Name"), od, cust))
    n = len(rows)
    base = {"today": today,
            "title": "NDS — pending orders, not yet activated",
            "columns": COLS,
            "color_fn": lambda st, _h: "FFF2CC" if st else "",
            }
    sub = ("Crew orders on Carlos's SaraPlus with no activation yet — {} as "
           "of {} (pulled {}). Active and canceled excluded."
           .format("{} order{}".format(n, bp.plural(n)) if n
                   else "none right now",
                   today.strftime("%B %d, %Y"), f"{pulled_at:%H:%M}"))
    reps = bp.by_rep(rows)
    outs = []
    if n <= 20 or len(reps) < 2:
        work = dict(base, count=n, subtitle=sub,
                    sections=[{"key": "p", "title": None, "rows": rows,
                               "reps": reps, "empty_note":
                               "Nothing pending — every crew order is "
                               "activated or closed."}])
        out = OUT_DIR / "nds_pending_orders.png"
        pending_png.render(work, out)
        outs = [out]
    else:
        acc, cut = 0, 1
        for i, (_rep, rr) in enumerate(reps):
            acc += len(rr)
            if acc >= n / 2:
                cut = i + 1
                break
        cut = min(cut, len(reps) - 1)
        for i, part in enumerate((reps[:cut], reps[cut:]), 1):
            prows = [x for _rep, rr in part for x in rr]
            work = dict(base, count=len(prows),
                        title=base["title"] + f" ({i} of 2)",
                        subtitle=sub + f"  Part {i} of 2.",
                        sections=[{"key": "p", "title": None,
                                   "rows": prows, "reps": part,
                                   "empty_note": ""}])
            out = OUT_DIR / f"nds_pending_orders_{i}.png"
            pending_png.render(work, out)
            outs.append(out)
    log(f"[nds] pending (SARAPLUS): {n} order(s), {len(outs)} image(s)")
    return outs if len(outs) > 1 else outs[0]


# Carlos 2026-11-09 ("on this NDS order log report we need to add in the
# phone number for each line, in between the package and status column"):
# the crew's per-rep tabs carry the line's number (spe.TN — the All tab's
# Customer Phone column) between Package and Status, headed Phone Number.
# The house NDS rep tabs drop the number, and Raf's NDS offices keep theirs:
# this layout rides only on the crew's build below.
# 2026-11-10 (Carlos: "can we also add in the zip code on file"): the
# customer's zip (the export's 'Customer Zip Simple') rides along as a crew-
# only extra column -- Zip Code right after Phone Number on the rep tabs,
# Customer Zip at the end of the All tab. The export is Tableau's NDS-SN
# order log, not SaraPlus (whose wireless feed carries no address).
CREW_EXTRA_COLUMNS = [
    ("Customer Zip", "Customer Zip", ("customer zip simple", "customer zip", "zip")),
    # 11/11 (Carlos: "does our order log have a churn bucket column like b2b
    # had so we can see what disconnects are falling into what column?"):
    # the export carries none, so it is computed from the activation date
    # (nds_orderlog.churn_bucket) -- Tableau's 0-30 Day / 30 Day / 60 Day /
    # 90 Day / 120 Day columns. Right after Status on the rep tabs.
    ("Churn Bucket", "Churn Bucket", None),
]
# Carlos 2026-11-11 ("Let's add in: the wireless order number, BAN, the
# line, the type, device, ship date, delivered, port status, last updated"):
# the Vantura NDS Order Log TAB's own columns, on the crew's workbook too.
# The workbook is Tableau and the tab is the SaraPlus wireless feed, so each
# Tableau line is joined to its tab row by the line's phone number
# (order_log_tab.LineIndex over order_log_tab.preview = the rows the tab
# will carry after its own refresh later in the run). (tab header, workbook
# header): the tab's "Type" (Port / New / Upgrade) is "Line Type" on the
# workbook, whose Type already means Phone / Tablet / Wearable.
CREW_TAB_COLUMNS = [
    ("Wireless Order #", "Wireless Order #"), ("BAN", "BAN"), ("Line", "Line"),
    ("Type", "Line Type"), ("Device", "Device"), ("Ship Date", "Ship Date"),
    ("Delivered", "Delivered"), ("Port Status", "Port Status"),
    ("Last Updated", "Last Updated"),
]
CREW_TEXT_COLUMNS = ("Wireless Order #", "BAN")     # kept as text in the workbook
# Rep-tab order mirrors the tab's where the pinned placements allow: Package,
# Phone Number, Zip Code, Status, Churn Bucket stay contiguous (11/9-11/11).
CREW_REP_TAB_COLUMNS = [
    "Order Date", "Activation Date", "Customer Name", "SPM Number",
    "Wireless Order #", "BAN", "Line", "Line Type", "Type", "Device",
    "Next Up", "Package", "Customer Phone", "Customer Zip", "Status",
    "Churn Bucket", "Ship Date", "Delivered", "Port Status", "Last Updated",
    "Install Date", "Ported From", "Tier Bonus $",
]
CREW_REP_TAB_DISPLAY = {"Customer Phone": "Phone Number", "Customer Zip": "Zip Code"}


def crew_extra_columns(index=None):
    """CREW_EXTRA_COLUMNS plus the tab columns, each read off `index`
    (order_log_tab.LineIndex) by the row's phone number + DSI #. None =
    every tab column blank (no usable feed / tab rows today)."""
    def col(tab_header):
        def fn(get):
            if index is None:
                return ""
            return index.value(tab_header, phone=get("sp.Customer Phone"),
                               dsi=get("sp.SPM Number"))
        return fn
    return list(CREW_EXTRA_COLUMNS) + [(wb, wb, col(tab)) for tab, wb in CREW_TAB_COLUMNS]


def build_order_log(cols, crew, today, log=print) -> Path:
    """The crew's lines as a status-colored workbook. SaraPlus relay first
    (Carlos 2026-10-08: "lets make this come from sara plus instead"),
    Tableau when the relay is missing or stale."""
    # The wireless per-line feed first (Carlos 2026-10-29: B2B-style
    # workbook — All Reps / Pending by Rep / Paycheck by Week / tab per
    # rep, with customer first+last names, which only this feed carries).
    # THE house format (Carlos 2026-10-29, after the Activation/Pay Week
    # screenshot): the SAME renderer Raf's #alphalete-sales log and every
    # NDS office's log use — office_metrics.nds_orderlog through
    # uploaded.order_log's column_profile. Pay Period tab first, per-rep
    # tabs with "Week m/d to m/d • Paid Friday m/d" banners, the
    # Pending / Disconnect / Cancel section, and the Activation/Pay Week
    # calendar under every rep tab.
    try:
        from automations.office_metrics import nds_orderlog as NOL
        path = pull(today)
        # NOL.load wants an EXACT normalized owner; Carlos's cell carries
        # the office suffix, so match the way load_crew does.
        _all = NOL._read_csv(path)
        header2 = _all[0] if _all else []
        _oc = next((i for i, h in enumerate(header2)
                    if NOL._norm_h(h).startswith("owner")), 0)
        rows2 = [r for r in _all[1:]
                 if len(r) > _oc and "CARLOS" in str(r[_oc]).upper()
                 and "HIDALGO" in str(r[_oc]).upper()]
        if rows2:
            index = None
            try:
                from automations.nds_metrics import order_log_tab
                tab_rows = order_log_tab.preview(today, log=log)
                if tab_rows:
                    index = order_log_tab.LineIndex(tab_rows)
            except Exception as e:  # noqa: BLE001 -- tab columns blank; the log still ships
                log(f"[nds] house order log: tab columns unavailable "
                    f"({type(e).__name__}: {str(e)[:120]}) -- left blank")
            x, n = NOL._render_order_log("Carlos Hidalgo", header2, rows2,
                                         today, OUT_DIR,
                                         rep_tab_columns=CREW_REP_TAB_COLUMNS,
                                         rep_tab_display=CREW_REP_TAB_DISPLAY,
                                         extra_columns=crew_extra_columns(index),
                                         text_columns=CREW_TEXT_COLUMNS)
            log(f"[nds] house order log: {n} line(s) -> {Path(x).name}")
            if index is not None:
                log(f"[nds] house order log: tab columns matched {len(index.hits)} "
                    f"of {len(index.hits) + len(index.misses)} line(s)")
            else:
                log("[nds] house order log: tab columns blank (no feed/tab rows today)")
            return Path(x)
        log("[nds] house order log: no rows for Carlos — falling back")
    except Exception as e:  # noqa: BLE001
        log(f"[nds] house order log failed ({type(e).__name__}: "
            f"{str(e)[:140]}) — falling back")
    # IDENTICAL-format path (Carlos 2026-10-29): the same shape_lines +
    # att_order_log.xlsx builder his old log used — paycheck-week banners,
    # pay boxes, Pending by Rep, the shared colour map — fed by the NDS
    # SOH + wireless per-line scrape with the activation-day tracker.
    try:
        from automations.sp_order_log.run import build_artifacts_nds
        return build_artifacts_nds(out_dir=OUT_DIR, today=today,
                                   log=log)["xlsx"]
    except Exception as e:  # noqa: BLE001 — fall through to the plainer
        log(f"[nds] identical-format log failed ({type(e).__name__}: "
            f"{str(e)[:140]}) — falling back")
    from automations.nds_metrics import order_xlsx, wireless_pull
    wcache = wireless_pull.cached(today)
    if wcache:
        orders, wlines = wireless_pull.parse(wcache.read_bytes(), log=log)
        if wlines:
            return order_xlsx.build(orders, wlines, today, OUT_DIR, log=log)
    soh = load_soh(log=log)
    if soh:
        return build_order_log_soh(soh[0], soh[1], today, soh[2], log=log)
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    FILL = {"posted": "C6EFCE", "confirmed": "FFF2CC", "shipped": "FFF2CC",
            "disconnected": "FFC7CE", "canceled": "FFC7CE",
            "cancelled": "FFC7CE"}
    want = [
        ("Rep", ("rep",)),
        ("Order Date", ("sp.order date",)),
        ("Customer", ("customer name",)),
        ("SPM", ("sp.spm number",)),
        ("SPE", ("spe.name",)),
        ("Status", ("dtr status", "spe.status")),
        ("Active Date", ("dtr active date", "activatoin date", "dtr first available")),
        ("Product", ("product type (broken out)", "product")),
        ("Provider", ("spe.provider",)),
        ("Churn Bucket", ("churn buckets",)),
        ("Days to Disc", ("days to disconnect",)),
        ("Disc Reason", ("disconnect reason",)),
        ("Bonus Eligible $", ("bonus eligible",)),
    ]
    ix = [(label, cols.find(*cands)) for label, cands in want]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "NDS Order Log"
    ws.append([label for label, _ in ix])
    for c in ws[1]:
        c.font = Font(bold=True)
    i_rep = cols.need("rep", "rep")
    i_od = cols.need("order date", "sp.order date")
    i_st = cols.find("dtr status", "spe.status")
    rows = sorted((r for r in crew
                   if (_parse_date(_c(cols, r, i_od)) or dt.date.min)
                   >= NDS_SINCE),
                  key=lambda r: (_c(cols, r, i_rep),
                                 _parse_date(_c(cols, r, i_od))
                                 or dt.date.min))
    for r in rows:
        ws.append([_c(cols, r, i) for _, i in ix])
        st = _c(cols, r, i_st).lower()
        fill = FILL.get(st)
        if fill:
            for cell in ws[ws.max_row]:
                cell.fill = PatternFill("solid", fgColor=fill)
    for col_cells in ws.columns:
        w = max((len(str(c.value or "")) for c in col_cells), default=8)
        ws.column_dimensions[col_cells[0].column_letter].width = min(
            max(w + 2, 9), 36)
    ws.freeze_panes = "A2"
    out = OUT_DIR / "NDS Order Log {}.xlsx".format(
        today.strftime("%m-%d-%Y"))
    wb.save(out)
    log(f"[nds] order log workbook: {len(rows)} line(s)")
    return out


def _activation_counts(cols, crew, today):
    """Per rep + crew total: sold / activated by sale-date bucket. Tablets,
    wearables and upgrades are not orders (Carlos 2026-11-10: "tablets
    watches and upgrades we should not count towards pending orders or
    activations") -- the rule lives in nds_churn.compute.counts_as_order so
    this board and the NDS CHURN tab's rate agree; the dropped count rides
    under '__EXCLUDED__'."""
    from automations.nds_churn import compute as NCC
    i_od = cols.need("order date", "sp.order date")
    i_st = cols.find("dtr status", "spe.status")
    i_rep = cols.need("rep", "rep")
    i_prod = cols.find("product type (broken out)", "product type")
    i_tn = cols.find("spe.tn type", "tn type")
    i_dev = cols.find("device description")
    i_wt = cols.find("spe.wireless type", "wireless type")
    i_pkg = cols.find("package")
    out: Dict[str, dict] = {}
    excluded = 0

    def slot(key, bucket):
        return out.setdefault(key, {b: {"sold": 0, "act": 0}
                                    for b in BUCKETS})[bucket]

    for r in crew:
        od = _parse_date(_c(cols, r, i_od))
        if od is None:
            continue
        rec = {"prod": NCC.product_of(_c(cols, r, i_prod)),
               "tn_type": _c(cols, r, i_tn), "device": _c(cols, r, i_dev),
               "package": _c(cols, r, i_pkg), "wireless_type": _c(cols, r, i_wt)}
        if not NCC.counts_as_order(rec):
            excluded += 1
            continue
        age = (today - od).days
        bucket = ("0-30 Day" if 0 <= age <= 30
                  else "31-60 Day" if 31 <= age <= 60 else None)
        if bucket is None:
            continue
        st = _c(cols, r, i_st).lower()
        act = st in POSTED or st == "disconnected"   # was active before it fell
        for key in (_c(cols, r, i_rep) or "(no rep)", "__TOTAL__"):
            c = slot(key, bucket)
            c["sold"] += 1
            if act:
                c["act"] += 1
    out["__EXCLUDED__"] = excluded
    return out


def build_activation_png(cols, crew, today, log=print) -> Path:
    """Every sale on his code, like the week-ending boards (everyones_lines):
    a sale under someone else's login on the real seller's row, a rep off the
    list in the total only."""
    from automations.b2b_metrics.rep_boards import render_table_png
    from automations.vantura_churn.fill import BANDS
    counts = _activation_counts(cols, everyones_lines(cols, crew, log=lambda *_a, **_k: None), today)
    excluded = counts.pop("__EXCLUDED__", 0)
    on_list = getattr(cols, "on_list", None)

    def _color(bucket, rate):
        for floor, name in BANDS[_BAND_KEY[bucket]]:
            if rate >= floor:
                return name.capitalize()
        return ""

    def _cells(d):
        cells = {}
        for b in BUCKETS:
            c = d.get(b) or {}
            if not c.get("sold"):
                cells[b] = {}
                continue
            rate = c["act"] / c["sold"]
            cells[b] = {"act": str(c["sold"]), "disc": str(c["act"]),
                        "rate": f"{round(rate * 100, 1)}%",
                        "color": _color(b, rate)}
        return cells

    rows, off = [("Crew Total (all reps)", "", True, _cells(counts["__TOTAL__"]))], {}
    for rep in sorted(k for k in counts if k != "__TOTAL__"):
        if on_list and not on_list(rep):
            off[rep] = sum(c["sold"] for c in counts[rep].values())
            continue
        rows.append((rep, "", False, _cells(counts[rep])))
    if off:
        log("[nds] activation by rep: off the rep list, in the total only: "
            + ", ".join("%s=%d" % kv for kv in sorted(off.items(), key=lambda kv: -kv[1])))
    for b in BUCKETS:
        t = counts["__TOTAL__"][b]
        log(f"[nds] CREW {b}: {t['act']}/{t['sold']}")
    log(f"[nds] activation by rep: {excluded} tablet/wearable/upgrade line(s) not counted")
    return render_table_png(
        "NDS — ACTIVATION RATES BY REP",
        _src(f"Carlos's crew on his own NDS code — {today.strftime('%B %d, %Y')} "
             "(activated/sold by sale-date age from the D2D order log; phones, Air "
             "and Internet only — tablets, watches and upgrades not counted; cancels "
             "count as sold; Posted = activated; a sale under someone else's login counts "
             "for the real seller; total = every sale on his code, reps not on the rep "
             "list included)"),
        list(BUCKETS), rows, OUT_DIR / "nds_activation_by_rep.png")


def build_pending_png(cols, crew, today, log=print):
    """Chase list: sold in the last 31 days, not activated, not dead.
    SaraPlus relay first; Tableau fallback."""
    soh = load_soh(log=log)
    if soh:
        return build_pending_soh(soh[0], soh[1], today, soh[2], log=log)
    from automations.box_order_log import pending_png
    from automations.box_order_log import pending as bp
    i_od = cols.need("order date", "sp.order date")
    i_st = cols.find("dtr status", "spe.status")
    i_rep = cols.need("rep", "rep")
    i_cust = cols.find("customer name")
    COLS = ("Customer", "Sale Date", "Days Waiting", "Status")

    class _Row:
        def __init__(self, cells, status, rep, sale_date, business):
            self.cells, self.status = cells, status
            self.history = ()
            self.rep, self.sale_date = rep, sale_date
            self.fields = {"Rep Name": rep, "Business Name": business}

    rows = []
    for r in crew:
        od = _parse_date(_c(cols, r, i_od))
        if od is None or (today - od).days > 31 or od < NDS_SINCE:
            continue
        st = _c(cols, r, i_st)
        sl = st.lower()
        if sl in POSTED or sl in DEAD:
            continue
        cust = _c(cols, r, i_cust)
        rows.append(_Row((cust, od.strftime("%m/%d/%Y"),
                          str((today - od).days), st or "—"),
                         sl, _c(cols, r, i_rep), od, cust))
    n = len(rows)
    work = {"today": today, "count": n,
            "title": "NDS — pending orders, not yet activated",
            "subtitle": ("Crew lines sold in the last 31 days with no "
                         "activation yet — {} as of {}. Confirmed/Shipped/"
                         "blank statuses; Posted and dead lines excluded."
                         .format("{} line{}".format(n, bp.plural(n)) if n
                                 else "none right now",
                                 today.strftime("%B %d, %Y"))),
            "columns": COLS,
            "color_fn": lambda st, _h: {"shipped": "FFF2CC",
                                        "confirmed": "FFF2CC"}.get(st, ""),
            "sections": [{"key": "pending", "title": None, "rows": rows,
                          "reps": bp.by_rep(rows),
                          "empty_note": "Nothing pending — every crew line "
                                        "is activated or closed."}]}
    out = OUT_DIR / "nds_pending_orders.png"
    pending_png.render(work, out)
    log(f"[nds] pending orders: {n} line(s)")
    return out


def build_churn_rolloff_png(cols, crew, today, log=print) -> Path:
    """The 0-30 rolloff list — the log's own churn columns do the dating."""
    from automations.b2b_metrics.rep_boards import render_table_png
    i_od = cols.need("order date", "sp.order date")
    i_st = cols.find("dtr status", "spe.status")
    i_rep = cols.need("rep", "rep")
    i_cust = cols.find("customer name")
    i_fa = cols.find("dtr active date", "activatoin date", "dtr first available")
    i_dtd = cols.find("days to disconnect")
    i_why = cols.find("disconnect reason")
    i_bkt = cols.find("churn buckets")

    rows_out, n_disc = [], 0
    for r in crew:
        if _c(cols, r, i_st).lower() != "disconnected":
            continue
        bucket = _c(cols, r, i_bkt)
        if bucket and "0-30" not in bucket and "0 - 30" not in bucket:
            continue                     # only the 0-30 window chase list
        act = _parse_date(_c(cols, r, i_fa)) or _parse_date(_c(cols, r, i_od))
        dtd = _c(cols, r, i_dtd)
        disc_day = None
        try:
            if act and dtd:
                disc_day = act + dt.timedelta(days=int(float(dtd)))
        except ValueError:
            pass
        ages_off = (act + dt.timedelta(days=30)) if act else None
        days_left = (ages_off - today).days if ages_off else None
        n_disc += 1
        rows_out.append(((days_left if days_left is not None else 99),
                         (_c(cols, r, i_rep), "", False, {
            "Days Left": {"act": "", "disc": "",
                          "rate": str(days_left) if days_left is not None
                          else "?", "color": ""},
            "Customer": {"rate": _c(cols, r, i_cust)},
            "Activated": {"rate": act.strftime("%m/%d") if act else ""},
            "Disconnected": {"rate": disc_day.strftime("%m/%d")
                             if disc_day else ""},
            "Reason": {"rate": (_c(cols, r, i_why) or "")[:28]},
        })))
    rows_out.sort(key=lambda t: t[0])
    cols_list = ["Days Left", "Customer", "Activated", "Disconnected",
                 "Reason"]
    table = [t[1] for t in rows_out] or [
        ("No 0-30 disconnects right now", "", True,
         {c: {} for c in cols_list})]
    log(f"[nds] churn rolloff: {n_disc} disconnected line(s) in 0-30")
    return render_table_png(
        "NDS — 0-30 DAY ROLLOFF LIST",
        f"Carlos's crew on his own NDS code — {today.strftime('%B %d, %Y')} "
        "(disconnected lines still inside the 0-30 window, soonest to age "
        "off first; dates from the log's own churn columns)",
        cols_list, table, OUT_DIR / "nds_customer_churn.png")


def build_churn_rates_png(cols, crew, today, log=print) -> Path:
    """Crew churn per product per bucket — computed, since the D2D CHURN
    views only know offices."""
    from automations.b2b_metrics.rep_boards import render_table_png
    i_od = cols.need("order date", "sp.order date")
    i_st = cols.find("dtr status", "spe.status")
    i_prod = cols.find("product type (broken out)", "product")
    agg: Dict[str, dict] = {}
    for r in crew:
        od = _parse_date(_c(cols, r, i_od))
        if od is None:
            continue
        age = (today - od).days
        bucket = ("0-30 Day" if 0 <= age <= 30
                  else "31-60 Day" if 31 <= age <= 60 else None)
        if bucket is None:
            continue
        st = _c(cols, r, i_st).lower()
        if not (st in POSTED or st == "disconnected"):
            continue                       # churn base = activated lines
        prod = _c(cols, r, i_prod) or "(unknown)"
        for key in (prod, "__ALL__"):
            c = agg.setdefault(key, {b: {"act": 0, "disc": 0}
                                     for b in BUCKETS})[bucket]
            c["act"] += 1
            if st == "disconnected":
                c["disc"] += 1

    def _cells(d):
        cells = {}
        for b in BUCKETS:
            c = d.get(b) or {}
            if not c.get("act"):
                cells[b] = {}
                continue
            rate = c["disc"] / c["act"]
            cells[b] = {"act": str(c["act"]), "disc": str(c["disc"]),
                        "rate": f"{round(rate * 100, 1)}%",
                        "color": ("Green" if rate < 0.04 else
                                  "Yellow" if rate < 0.06 else "Red")}
        return cells

    rows = [("Crew Total (all products)", "", True,
             _cells(agg.get("__ALL__", {})))]
    for prod in sorted(k for k in agg if k != "__ALL__"):
        rows.append((prod, "", False, _cells(agg[prod])))
    return render_table_png(
        "NDS — CHURN RATES",
        f"Carlos's crew on his own NDS code — {today.strftime('%B %d, %Y')} "
        "(disconnects ÷ activated lines, by sale-date age; provisional "
        "bands green<4% yellow<6% until the NDS comp sets real ones)",
        list(BUCKETS), rows, OUT_DIR / "nds_churn_rates.png")


def build_activation_overview(cols, crew, today, log=print) -> Path:
    """#4 Activation Report Overview -- Posted / Cancelled / Still Open per
    rep for the last and the running week, every LINE one (Carlos's counting
    rule). Since 2026-12-10 it is the revenue table's own lines, counted
    (log_revenue.count_tables): Mon-Sun by the day AT&T activated the line,
    like the deposit. It was whole SaraPlus orders in Sun-Sat weeks, so a
    Sunday's activations sat in the wrong week and an order counted in full
    the day its first line went active (84 for a week the deposit paid 87).
    SaraPlus is the backup when the order log can't be read."""
    from automations.nds_metrics import line_revenue
    return line_revenue.build_counts(activation_lines(cols, crew, today, log=log),
                                     OUT_DIR / "nds_activation_overview.png", log=log)


CHURN_SECTIONS = (("nonbyod", "WIRELESS \u2014 NON-BYOD (financed phones)"),
                  ("byod", "WIRELESS \u2014 BYOD (customer's own phone)"),
                  ("air", "INTERNET AIR"))


def churn_section_for(product_label: str, rec: dict) -> Optional[str]:
    """Which of the three Churn by Rep tables a line belongs to: wireless
    lines split by nds_churn.compute.is_byod, Air on its own, fiber Internet
    and unknown products left out."""
    from automations.nds_churn import compute as NCC
    prod = NCC.product_of(product_label)
    if prod == "Wireless":
        return "byod" if NCC.is_byod(rec) else "nonbyod"
    if prod == "Air":
        return "air"
    return None


def _churn_band(rate: float) -> str:
    return "Green" if rate < 0.04 else "Yellow" if rate < 0.06 else "Red"


def _national_churn_cells(today, log=print):
    """-> (cells, note) for the NATIONAL AVERAGE row: the national 0-30 / 30
    day churn off Smart Circle's all-owners Churn Rates view (its own Average
    row; the sum over every rep as the fraction). Today's cached pull
    (nds_churn's reconcile) first, a fresh pull when there is none; ({},
    reason) when that fails. The view is every NDS office's port phone
    lines together -- it does not split BYOD from non-BYOD or carry Air."""
    from automations.nds_churn.run import OUT_DIR as CHURN_OUT
    from automations.office_metrics import nds_churn as NC
    from automations.nds_metrics import sara_orderlog
    path, asof = CHURN_OUT / f"nds_churn_view_{today.isoformat()}.csv", ""
    if sara_orderlog.on() and not path.exists():      # Tableau is down: the last view it gave us, dated
        for back in range(1, 4):
            d = today - dt.timedelta(days=back)
            p = CHURN_OUT / f"nds_churn_view_{d.isoformat()}.csv"
            if p.exists() and p.stat().st_size > 200:
                path, asof = p, f"as of {d.month}/{d.day}, "
                break
        else:
            return {}, "view not available today"
    try:
        if not (path.exists() and path.stat().st_size > 200):
            path.parent.mkdir(parents=True, exist_ok=True)
            NC._fetch(path, verbose=False)
        nat = NC.national_average(path)
    except Exception as e:  # noqa: BLE001 -- the crew tables never wait on it
        log(f"[nds] churn by rep: national average unavailable ({type(e).__name__}: {str(e)[:100]})")
        return {}, "view not available today"
    cells = {}
    for col, period in (("0-30 Day", "0-30"), ("31-60 Day", "30")):
        a = nat["average"].get(period) or {}
        s_ = nat["summed"].get(period) or {}
        pct_txt = a.get("pct") or s_.get("pct") or ""
        try:
            rate = float(str(pct_txt).replace("%", "")) / 100.0
        except ValueError:
            rate = None
        if rate is None:
            cells[col] = {}
            continue
        num = a.get("num") if a.get("num") is not None else s_.get("num")
        den = a.get("denom") if a.get("denom") is not None else s_.get("denom")
        cells[col] = {"rate": f"{round(rate * 100, 1)}%", "color": _churn_band(rate),
                      **({"disc": str(int(round(num))), "act": str(int(round(den)))}
                         if num is not None and den else {})}
    log(f"[nds] churn by rep: national average {cells.get('0-30 Day', {}).get('rate', 'n/a')} 0-30 "
        f"({nat['owners']} office(s), {nat['reps']} rep(s) on the view)")
    return cells, f"{asof}{nat['owners']} offices, {nat['reps']} reps"


def build_churn_by_rep_png(cols, crew, today, log=print) -> Path:
    """#11 Churn by Rep -- three tables under the national average (Carlos
    2026-11-14: "one that has all of the wireless orders without the BYODs,
    one that's got just the BYODs, one for the Airs. Above them all ... the
    country's national average"). Disconnects / activated per rep per
    POSTED-date bucket on the NDS CHURN tab's own rules (nds_churn.compute.
    rep_churn; until 2026-11-21 it was sale-date buckets over every wireless
    line and did not match that tab); each table worst 0-30 churn first
    (churn_rep_order)."""
    from automations.b2b_metrics.rep_boards import render_sections_png
    from automations.nds_churn import compute as NCC
    # Carlos 2026-11-21: "this isnt matching up with what i see on the churn
    # report" -- this picture bucketed every wireless line (upgrades and
    # tablets too) by SALE date; the NDS CHURN tab counts phones by POSTED
    # date. Same rules now (NCC.rep_churn = product_box per rep): each
    # table's 0-30 Crew Total IS that tab's Non-BYOD / BYODs / Air row.
    # The NDS CHURN tab mirrors Smart Circle's CHURNRATES view, which still
    # counts AT&T's posting (frozen since 12/5) -- read the export as SCI sent
    # it, not the SaraPlus-filled one, so this picture stays that tab's.
    raw = OUT_DIR / f"nds_raw_orderlog_{today.isoformat()}.csv"
    if raw.exists():
        cols, crew = load_crew(raw, log=lambda *_a, **_k: None)
    lines = NCC.records_from_rows(cols.header, crew)
    by_cls = NCC.rep_churn(lines, today)
    section_of = {"wireless": "nonbyod", "byod": "byod", "air": "air"}
    agg: Dict[tuple, dict] = {}
    dropped = 0
    for (cls, rep), d in by_cls.items():
        if cls not in section_of:
            dropped += sum(b["act"] for b in d.values()) if rep != NCC.TOTAL else 0
            continue
        agg[(section_of[cls], "__TOTAL__" if rep == NCC.TOTAL else rep)] = d
    box = NCC.product_box(lines, today)
    for cls, key in section_of.items():
        tot = (agg.get((key, "__TOTAL__")) or {}).get("0-30 Day") or {"act": 0, "disc": 0}
        same = (tot["act"], tot["disc"]) == (box[cls]["act"], box[cls]["disc"])
        log(f"[nds] churn by rep: {NCC.BOX_LABELS[cls]} 0-30 crew total {tot['disc']}/{tot['act']} "
            f"{'= the churn report box' if same else '!= the churn report box %d/%d' % (box[cls]['disc'], box[cls]['act'])}")

    def _cells(d):
        cells = {}
        for b in BUCKETS:
            c = d.get(b) or {}
            if not c.get("act"):
                cells[b] = {}
                continue
            rate = c["disc"] / c["act"]
            cells[b] = {"act": str(c["act"]), "disc": str(c["disc"]),
                        "rate": f"{round(rate * 100, 1)}%", "color": _churn_band(rate)}
        return cells

    # Carlos 2026-11-14 pm: the three tables side by side, and the national
    # average inside each one, right above its Crew Total. Smart Circle's
    # view is one number for every NDS office's port phone lines (no BYOD /
    # non-BYOD split, no Air), so both wireless tables carry that number,
    # labelled as such, and the Air table says the view has none.
    nat_cells, nat_note = _national_churn_cells(today, log=log)
    nat_wireless = (f"NATIONAL AVG \u2014 all NDS offices, wireless port lines ({nat_note})"
                    if nat_cells else f"NATIONAL AVG \u2014 {nat_note}")
    sections = []
    for key, heading in CHURN_SECTIONS:
        nat_row = (("NATIONAL AVG \u2014 not on Smart Circle's view", "", True, {})
                   if key == "air" else (nat_wireless, "", True, nat_cells))
        total = agg.get((key, "__TOTAL__"))
        rows = [nat_row]
        if not total:
            rows.append(("Crew Total \u2014 no activated lines in the window", "", True, {}))
            sections.append((heading, rows))
            continue
        rows.append(("Crew Total", "", True, _cells(total)))
        sec = {(rep, ""): d for (s_, rep), d in agg.items() if s_ == key and rep != "__TOTAL__"}
        for (rep, _p) in churn_rep_order(sec):
            rows.append((rep, "", False, _cells(sec[(rep, "")])))
        sections.append((heading, rows))
    n_rows = sum(len(rows) for _h, rows in sections)
    log(f"[nds] churn by rep: 3 tables side by side, {n_rows} row(s), {dropped} Internet "
        "line(s) left out, worst 0-30 churn first")
    return render_sections_png(
        "NDS \u2014 CHURN BY REP",
        f"Carlos's crew on his own NDS code \u2014 {today.strftime('%B %d, %Y')} "
        "(disconnects \u00f7 activated by ACTIVATION-date age, the NDS CHURN report's rules: "
        "phones only, no upgrades / tablets / watches -- each Crew Total = that report's row; "
        "wireless non-BYOD / wireless BYOD / Internet Air, worst 0-30 day churn first; "
        "NATIONAL AVG = Smart Circle's all-offices Churn Rates view, port phone lines; "
        "provisional bands green<4% yellow<6%)",
        list(BUCKETS), [], sections, OUT_DIR / "nds_churn_by_rep.png", layout="row")


def build_office_churn(cols, crew, today, log=print) -> Path:
    """The Wireless Churn table (Non-BYOD | BYOD | both, by Tableau's churn buckets, the tier charts beside it) for
    Carlos's office, off the SaraPlus stand-in order log (Carlos 2026-12-15: "I also don't see the churn table on
    here"). SARA_ONLY: owner_churn.py draws the owners' one off Tableau every other day."""
    from automations.nds_metrics import owner_churn
    return owner_churn.office_picture(cols.header, getattr(cols, "owner_lines", None) or crew, today,
                                      OUT_DIR / f"nds_office_churn_{today.isoformat()}.png", log=log)


def churn_rep_order(agg: Dict[tuple, dict]) -> List[tuple]:
    """The (rep, product) keys of a churn-by-rep aggregate, worst 0-30 day
    churn first (Carlos 2026-11-14: "instead of organizing it alphabetically,
    let's organize it by the people that have the worst churn at the top, and
    then the people with the best one at the bottom"). A rep ranks on the
    rate across all their products; ties go to more disconnects, then more
    activated lines, then the name. Reps with no 0-30 activations go last.
    A rep's product rows stay together, products alphabetical."""
    per_rep: Dict[str, dict] = {}
    for (rep, _prod), d in agg.items():
        if rep == "__TOTAL__":
            continue
        c = d.get("0-30 Day") or {}
        t = per_rep.setdefault(rep, {"act": 0, "disc": 0})
        t["act"] += int(c.get("act", 0) or 0)
        t["disc"] += int(c.get("disc", 0) or 0)

    def key(rep):
        t = per_rep[rep]
        rate = (t["disc"] / t["act"]) if t["act"] else -1.0
        return (-rate, -t["disc"], -t["act"], rep.lower())
    return [(rep, prod) for rep in sorted(per_rep, key=key)
            for prod in sorted(p for (r, p) in agg if r == rep)]


def sow_rates():
    global _SOW
    if _SOW is None:
        import json as _json
        _SOW = _json.loads((Path(__file__).parent
                            / "sow_rates.json").read_text())
    return _SOW


def price_order(ix, r) -> float:
    """One SaraPlus order priced on the ATT-D2D-OOF Schedule A at BASE COMP
    (Tier 3-3 — Carlos 2026-10-09: 'assume base comp for now'). OOF rates
    (this IS the OOF program; the export carries no IF/OOF flag). BYOD lines
    are priced as BYOD PORTS (ports dominate; the export doesn't split BYOD
    new vs port). Add-ons (Next Up / Unlimited / Protect) aren't in the
    export yet — stated on every board that shows these dollars."""
    sw = sow_rates()["wireless"]

    def _n(col):
        try:
            return max(0, int(float(_soh_cell(ix, r, col) or 0)))
        except ValueError:
            return 0

    port = _n("Port Line Count")
    byod = _n("BYOD Line Count")
    new = _n("New Line Count")
    upg = _n("Upgrade Line Count")
    port_nb = max(0, port - byod)
    byod_paid = min(byod, port) if port else byod
    return (port_nb * sw["port_nonbyod"]["OOF"]
            + byod_paid * sw["port_byod"]["OOF"]
            + max(0, byod - byod_paid) * sw["port_byod"]["OOF"]
            + new * sw["new_line"]
            + upg * sw["upgrade_voice"])


def build_activation_revenue(cols, crew, today, log=print) -> Path:
    """#5 Activation Revenue Overview — activated $ per rep by activation
    week, SaraPlus orders priced on the SOW at base comp."""
    from automations.att_order_log import payout as ap
    from automations.box_order_log import png as bpng
    soh = load_soh(log=log)
    if not soh:
        raise RuntimeError("activation revenue needs the SaraPlus relay")
    ix, orders, pulled_at = soh
    ls, le, ts, te = ap.week_bounds(today)
    reps: Dict[str, dict] = {}
    for r in orders:
        rep = _soh_cell(ix, r, "User Name")
        if not rep:
            continue
        a = reps.setdefault(rep, {"posted_last": 0.0, "posted_this": 0.0,
                                  "open": 0.0, "can_last": 0.0,
                                  "can_this": 0.0})
        amt = price_order(ix, r)
        st = _soh_cell(ix, r, "Wireless Status").lower()
        act = _parse_date(_soh_cell(ix, r, "Wireless Active Date"))
        if "cancel" in st or "disconnect" in st:
            which = "can_last" if (act and ls <= act <= le) else "can_this"
            a[which] += amt
        elif act is None:
            a["open"] += amt
        elif ls <= act <= le:
            a["posted_last"] += amt
        elif ts <= act <= te:
            a["posted_this"] += amt

    def _table(start, end, pk, ck):
        rows = [{"rep": rep, "posted": round(a[pk]),
                 "pending": round(a["open"]), "canceled": round(a[ck])}
                for rep, a in reps.items()]
        rows.sort(key=lambda x: (-x["posted"], x["rep"].lower()))
        totals = {k: sum(x[k] for x in rows)
                  for k in ("posted", "pending", "canceled")}
        return {"label": ap.label(start, end), "rows": rows,
                "totals": totals}

    tables = {"last": _table(ls, le, "posted_last", "can_last"),
              "this": _table(ts, te, "posted_this", "can_this")}
    out = OUT_DIR / "nds_activation_revenue.png"
    saved = list(bpng.COLS)
    bpng.COLS[:] = [("Rep Name", "rep", "left"),
                    ("Posted $", "posted", "center"),
                    ("Cancelled $", "canceled", "center"),
                    ("Still Open $", "pending", "center")]
    try:
        bpng.render(tables, out, money=True,
                    subtitle="NDS — activated $ by activation week, "
                             "ATT-D2D-OOF SOW at BASE COMP (Tier 3-3, OOF "
                             "rates; BYOD priced as BYOD port; add-ons not "
                             f"in the export). SaraPlus pulled "
                             f"{pulled_at:%H:%M}.")
    finally:
        bpng.COLS[:] = saved
    log("[nds] activation revenue (SARAPLUS + SOW base comp)")
    return out


def build_override_board(cols, crew, today, log=print) -> Path:
    """NDS Leader Overrides, SECTIONS layout (Carlos 2026-10-29): one
    section per tree leader with first-gen trainees. Each trainee row =
    what the DD actually PAID them for the latest settled week (the
    Scoutly RAW tab, NDS Wireless campaign — SaraPlus statuses lag the
    per-line payouts, so the deposit is the only source that matches
    itself), then the leader's total with the override at 2.5/5/7.5/10%.
    First generation only."""
    import collections
    from PIL import Image, ImageDraw
    from automations.recruiting_report.fill import open_by_key
    from automations.sales_boards.render import _title_font, title_bar
    from automations.team_tree import run as TT
    from automations.total_knocks import guests as gst

    sh = open_by_key("1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY")
    raw = next(w for w in sh.worksheets()
               if w.title.strip().lower() == "raw")
    vals = raw.get_all_values()
    hix = {h: k for k, h in enumerate(vals[0])}
    weeks = [r[0].strip() for r in vals[1:] if r and r[0].strip()]
    week = weeks[-1] if weeks else "?"

    def money(v):
        try:
            return float(str(v).replace("$", "").replace(",", "") or 0)
        except ValueError:
            return 0.0

    paid = collections.defaultdict(float)
    for r in vals[1:]:
        if (r and r[0].strip() == week
                and r[hix["Campaign"]].strip() == "NDS Wireless"):
            paid[r[hix["Rep Name"]].strip()] += money(
                r[hix["Total $ to ICD"]])
    log(f"[nds] overrides: DD week {week!r}, {len(paid)} paid rep(s), "
        f"${sum(paid.values()):,.0f} NDS total")

    _wk, reps, _roots, _sched = TT.build(today)

    def paid_for(name):
        t = gst._tokens(name)
        for rep, amt in paid.items():
            rt = gst._tokens(rep)
            if gst._subseq(t, rt) or gst._subseq(rt, t):
                return amt
        return 0.0

    sections = []
    for leader in reps:
        kids = list(leader.children)
        if not kids:
            continue
        rows = [(k.name, paid_for(k.name)) for k in kids]
        rows.sort(key=lambda x: -x[1])
        total = sum(v for _n, v in rows)
        sections.append((leader.name, rows, total))
    sections.sort(key=lambda s: -s[2])

    # ---------------- render: one table per leader, stacked ----------
    S = 2
    COLW = [230 * S, 95 * S, 80 * S, 80 * S, 80 * S, 80 * S]
    W = sum(COLW)
    ROW = 26 * S
    f_head = _title_font(13 * S)
    f_cell = _title_font(12 * S)
    HEADS = ["First Gen", "Paid $", "2.5%", "5%", "7.5%", "10%"]
    NAVY, LBLUE, GREY = (46, 84, 150), (178, 203, 233), (229, 229, 229)

    def table_height(n_rows):
        return ROW * (1 + n_rows + 1) + 14 * S

    H = 60 * S + sum(table_height(len(rows)) + 16 * S
                     for _l, rows, _t in sections)
    img = Image.new("RGB", (W + 24 * S, H), (255, 255, 255))
    d = ImageDraw.Draw(img)
    y = 8 * S
    d.text((12 * S, y),
           f"NDS Leader Overrides — DD WE {week} (what the deposit paid "
           "each first gen) x 2.5% / 5% / 7.5% / 10%",
           font=f_cell, fill=(90, 90, 90))
    y += 26 * S

    def row_out(cells, y, bg, bold=False):
        x = 12 * S
        for (val, w) in zip(cells, COLW):
            d.rectangle([x, y, x + w, y + ROW], fill=bg,
                        outline=(120, 120, 120))
            d.text((x + 6 * S, y + 5 * S), str(val),
                   font=f_head if bold else f_cell, fill=(20, 20, 20))
            x += w
        return y + ROW

    for leader, rows, total in sections:
        d.rectangle([12 * S, y, 12 * S + W, y + ROW], fill=NAVY)
        d.text((18 * S, y + 5 * S),
               f"{leader}  —  {len(rows)} first gen", font=f_head,
               fill=(255, 255, 255))
        y += ROW
        y = row_out(HEADS, y, LBLUE, bold=True)
        for name, amt in rows:
            y = row_out([name, f"${amt:,.0f}", f"${amt*.025:,.0f}",
                         f"${amt*.05:,.0f}", f"${amt*.075:,.0f}",
                         f"${amt*.10:,.0f}"], y, (255, 255, 255))
        y = row_out([f"{leader.split()[0].upper()} TOTAL",
                     f"${total:,.0f}", f"${total*.025:,.0f}",
                     f"${total*.05:,.0f}", f"${total*.075:,.0f}",
                     f"${total*.10:,.0f}"], y, GREY, bold=True)
        y += 16 * S
    out = OUT_DIR / "nds_override_board.png"
    img.crop((0, 0, img.width, min(img.height, y + 8 * S))).save(out)
    for leader, rows, total in sections:
        log(f"[nds] overrides {leader}: 1st-gen paid ${total:,.0f} -> "
            f"2.5% ${total*.025:,.0f} / 5% ${total*.05:,.0f} / "
            f"7.5% ${total*.075:,.0f} / 10% ${total*.10:,.0f}")
    return out


def build_knocks_final(cols, crew, today, log=print) -> Path:
    """Yesterday's LAST knocks board (Carlos 2026-10-28: "the last nds
    knocks board from the day prior should also be posted every morning
    in the NDS thread"). nds_oof renders all day into
    output/nds_oof/<date>/total_knocks_*.png on this machine — the newest
    one by mtime IS the day's final board. No render of its own: a day
    with no knocks run is an honest skip."""
    from automations.nds_oof.run import OUTPUT_DIR as _NOOF
    yday = today - dt.timedelta(days=1)
    cands = sorted((_NOOF / yday.isoformat()).glob("*knocks*.png"),
                   key=lambda q: q.stat().st_mtime)
    if not cands:
        raise RuntimeError(f"no knocks boards rendered for {yday}")
    log(f"[nds] knocks final: {cands[-1].name} "
        f"({dt.datetime.fromtimestamp(cands[-1].stat().st_mtime):%H:%M})")
    return cands[-1]


def sold_under_lines(cols, crew, lines, log=print):
    """-> (crew, lines, rules): both row lists with every line rung under
    someone else's SaraPlus login moved to its real seller (copies, the
    originals untouched) and the rules that did it. The rules are payroll's
    own (rep_order_log.sold_under_rules: the SOLD_UNDER_PAYROLL stretches +
    the board's 'Payroll Transfers' tab), so a row added there moves the
    sale here, on the order-log pictures and in the deposit alike. An
    unreadable list leaves the logins, as before ([] rules)."""
    try:
        from automations.nds_metrics import rep_order_log as ROL
        rules = ROL.sold_under_rules(log=log)
        if not rules:
            return crew, lines, []
        moved_lines, moved = ROL.apply_sold_under(cols, lines, rules)
        moved_crew = moved_lines if lines is crew else ROL.apply_sold_under(cols, crew, rules)[0]
    except Exception as e:  # noqa: BLE001 -- the board still ships, under the logins
        log(f"[nds] revenue board: NOTE sold-under moves not applied ({type(e).__name__}: {str(e)[:100]})")
        return crew, lines, []
    for (frm, to), n in sorted(moved.items()):
        log(f"[nds] revenue board: sold under -- {n} line(s) {frm} -> {to}")
    return moved_crew, moved_lines, rules


def everyones_lines(cols, crew, log=print) -> list:
    """Every line on his code, each under its real seller: what the by-team
    board and the owners' table count. The rep board and the two week-ending
    boards counted only the logins on his rep list until Carlos 2026-12-17
    ("Why is we 12/6 activation rate different on here than it is other
    reports" ... "fix it now")."""
    return sold_under_lines(cols, crew, getattr(cols, "owner_lines", None) or crew, log=log)[1]


def build_revenue_board(cols, crew, today, log=print) -> Path:
    """#1 Revenue Board — styled like the B2B one, base-comp mode, but
    priced from the TABLEAU NDS log, not SaraPlus. 2026-10-23: both
    SaraPlus dealers combined held ONE order from the last 7 days (crew
    data ends 10/19 — the switchover day); OOF orders route through the
    call center and reach SaraPlus days late, while the NDS-SN log carries
    this week's sales. Per line: port when 'Ported From' is set (else new),
    BYOD read from the Package string; SOW base-comp OOF rates."""
    from automations.vantura_revenue_board.run import (build_rows, render,
                                                       week_of)
    from automations.nds_metrics import revenue_extras as RX
    rates = sow_rates()
    i_od = cols.need("order date", "sp.order date")
    i_rep = cols.need("rep", "rep")
    i_port = cols.find("ported from", "port")
    i_tn = cols.find("spe.tn type", "tn type")
    idx = RX.column_index(cols)
    # Monday's board = the Mon-Sun week that just closed (Carlos 2026-11-16);
    # every week-based part below runs to `asof`, not to the run day.
    asof = RX.board_day(today)
    monday = week_of(asof)
    # Carlos 2026-11-03: "if you ever see a sale from someone not on the
    # list you still want to add it for the revenue board" -- every line on
    # his owner prices here; the crew roster never drops one.
    lines = getattr(cols, "owner_lines", None) or crew
    # Carlos 2026-11-28 ("Maria R. sold on 11/25, and Felix sold yesterday,
    # belongs to Yahir. Can you get that changed on the revenue sales
    # board"): a sale rung under someone else's SaraPlus login is the real
    # seller's on this board too -- its $, its apps, its tier orders, its
    # activated lines. Same moves as payroll and the order-log pictures.
    crew, lines, sold_under = sold_under_lines(cols, crew, lines, log=log)
    extra = sorted({_c(cols, r, i_rep) for r in lines}
                   - {_c(cols, r, i_rep) for r in crew} - {""})
    if extra:
        log(f"[nds] revenue board: +{len(extra)} rep(s) off the roster, "
            f"kept: {', '.join(extra)}")
    per_rep: Dict[str, dict] = {}
    for r in lines:
        od = _parse_date(_c(cols, r, i_od))
        rep = _c(cols, r, i_rep)
        if not rep or od is None or not (monday <= od <= asof):
            continue
        # Carlos 2026-11-15 pm ("ported new phones, BYODs, and AERS all have
        # a slightly different payout"): each sold line priced like the
        # deposit -- port $213 / $193 IF, BYOD port $188 / $168 IF, Internet
        # Air $93 (+$30 ABP), tablet / wearable $25, new-number line $25.
        # Before: every port $213 (BYOD read off the Package, which never
        # says it), Air and wearables $25 as "new lines".
        amt = RX.board_line_price(RX.line_rec(cols, r, idx), rates)
        rec = per_rep.setdefault(rep, {"days": {}, "elig": 0, "payable": 0})
        rec["days"][od] = rec["days"].get(od, 0.0) + amt
    rows, office = build_rows(per_rep, monday, asof, tiered=False)
    extra, note = None, ""
    if FLAGS.get("tier_columns"):
        # Carlos 2026-11-14: "to the left of the total revenue [or] all the
        # way to the far right ... multiple columns that show tier bonus
        # potential revenue while showing how many more orders they need to
        # get to that tier" -- one column per rep-tier band, far right.
        # Carlos 2026-11-15, after the Verizon board ("I like how the Verizon
        # one shows what tier they're on right next to the rep's week total
        # ... shows the rep how many lines they have activated this week"):
        # the TIER chip beside the week total, LINES ACTIVATED this week
        # ($ activated) as the first right-side column, the port-lines count
        # beside the order count after the name, the 4-week activation rate
        # + 0-30 day wireless non-BYOD churn cards top right, sales per rep
        # on the reps card -- revenue_extras.
        import collections as _coll
        i_spm = cols.find("sp.spm number", "spm number")
        headers, cells, counts = revenue_tier_columns(cols, lines, monday, i_od, i_rep,
                                                      i_port, i_tn, i_spm, log=log)
        ex = RX.gather(cols, lines, today, log=log, asof=asof, rules=sold_under)
        # Carlos 2026-11-15 pm: "just call it 23 apps, and then there should
        # be a breakdown of how many were new phones and how many were BYODs
        # ... only if it affects payout" -- the stacked name cell (first
        # name / rest), "N orders · M apps", two lines of what sold; the
        # OFFICE TOTAL row carries the sums (revenue_extras.apps_breakdown).
        bd = RX.apps_breakdown(cols, lines, idx, i_od, monday, asof)
        n_orders = 0
        for row in rows:
            n, plines = counts.get(row["rep"], (0, 0))
            n_orders += n
            row["extra"], _badge, row["tier"] = RX.row_extras(
                n, plines, RX.activated_for(row["rep"], ex["activated"]))
            row["near"] = RX.one_away(n)             # the whole row, one order from the next tier
            c = bd.get(row["rep"]) or _coll.Counter()
            row["rep_badge"] = RX.badge(n, c)
            row["breakdown"] = RX.tags_html(c)       # the WHAT SOLD column, far right
        off = bd.get(RX.OFFICE) or _coll.Counter()
        office["rep_badge"] = RX.badge(n_orders, off)
        office["breakdown"] = RX.tags_html(off)
        # Carlos 2026-11-15 night, the Verizon board's look ("make those
        # changes with our version equivalent"): one-line names + the
        # breakdown as its own far-right column, reps + sales/rep inside the
        # week-total card (reps card hidden), coloured week-ending boxes,
        # the churn % coloured by the SOW chart, an APP MIX card.
        extra = {"headers": [RX.ACTIVATED_HEADER] + headers[1:],
                 "cards": RX.cards(ex["weeks"], ex["churn"], off),
                 "tier_chip": True,
                 "week_extra": RX.week_extra(len(rows), off["apps"]),
                 "hide_reps": True,
                 "breakdown": {"header": RX.BREAKDOWN_HEADER, "pos": "right"},
                 # Carlos 2026-11-15 night: AT&T-blue header, "NDS Revenue
                 # Sales Board" centred, the logo top-left, no footer / note.
                 "brand": RX.BRAND}
        note = ""
        log("[nds] revenue board: %d app(s) sold this week on his owner -- %d new phone, %d BYOD, "
            "%d Air (+%d tablet/wearable, %d new-number, %d upgrade); %d Next Up; plans %d Premium / "
            "%d Extra / %d Value; %d order(s); %d rep(s) on the board"
            % (off["apps"], off["new phone"], off["byod"], off["air"], off["device"],
               off["new number"], off["upgrade"], off["nextup"], off["premium"], off["extra"],
               off["value"], off["orders"], len(rows)))
    out = render(rows, office, monday, asof,
                 OUT_DIR / "nds_revenue_board.png",
                 board_name="NDS Revenue Board", tiered=False, extra=extra, note=note)
    log(f"[nds] revenue board: week {monday:%m/%d}-{asof:%m/%d}")
    log(f"[nds] revenue board (styled, ALL lines on his owner): {len(rows)} rep(s), "
        f"crew ${sum(r['total'] for r in rows):,.0f}"
        + (", tier columns on" if extra else ""))
    return out


def team_week(cols, crew, today, log=print):
    """-> (monday, asof, [{rep, customers, lines, revenue}]) -- the NDS
    Revenue Board's own week and numbers, rep by rep (the Team Leaderboard,
    leaderboard.py): the same lines on his owner with the same sold-under
    moves, priced line by line the same way (week total = revenue), the
    tier orders (customers) and the apps (lines sold)."""
    lines = getattr(cols, "owner_lines", None) or crew
    crew, lines, _rules = sold_under_lines(cols, crew, lines, log=log)
    return week_figures(cols, lines, today, log=log)


def week_figures(cols, lines, today, log=print):
    """team_week's counting for any owner's order-log lines (owner_leaders.py:
    Khalil's, Colten's, Jairo's pages): no roster, no sold-under moves."""
    from automations.vantura_revenue_board.run import build_rows, week_of
    from automations.nds_metrics import revenue_extras as RX
    rates = sow_rates()
    i_od = cols.need("order date", "sp.order date")
    i_rep = cols.need("rep", "rep")
    i_port = cols.find("ported from", "port")
    i_tn = cols.find("spe.tn type", "tn type")
    i_spm = cols.find("sp.spm number", "spm number")
    idx = RX.column_index(cols)
    asof = RX.board_day(today)
    monday = week_of(asof)
    per_rep: Dict[str, dict] = {}
    for r in lines:
        od = _parse_date(_c(cols, r, i_od))
        rep = _c(cols, r, i_rep)
        if not rep or od is None or not (monday <= od <= asof):
            continue
        amt = RX.board_line_price(RX.line_rec(cols, r, idx), rates)
        rec = per_rep.setdefault(rep, {"days": {}, "elig": 0, "payable": 0})
        rec["days"][od] = rec["days"].get(od, 0.0) + amt
    rows, _office = build_rows(per_rep, monday, asof, tiered=False)
    _headers, _cells, counts = revenue_tier_columns(cols, lines, monday, i_od, i_rep, i_port,
                                                    i_tn, i_spm, log=log)
    bd = RX.apps_breakdown(cols, lines, idx, i_od, monday, asof)
    reps = [{"rep": row["rep"], "customers": int(counts.get(row["rep"], (0, 0))[0]),
             "lines": int((bd.get(row["rep"]) or {}).get("apps", 0)),
             "revenue": float(row["total"])} for row in rows]
    return monday, asof, reps


def build_team_leaderboard(cols, crew, today, log=print) -> Path:
    """The Team Leaderboard page of the Morning Reports PDF (Carlos
    2026-12-14; leaderboard.py has the why). Monday's page is the week that
    just closed, Mon-Sun ("Today's should show where everyone finished Monday
    - Sunday"); from Tuesday the week to date. In the thread every morning
    and texted in the morning file. Each tier shows what it pays a line
    (Carlos 2026-12-31: "add how much the tier is worth. like tier 1 is $30")."""
    from automations.nds_metrics import leaderboard as LB
    monday, asof, reps = team_week(cols, crew, today, log=log)
    final = today.weekday() == 0
    bands = tier_bands()
    out = LB.render(reps, monday, LB.through_day(today, asof), final,
                    OUT_DIR / "nds_team_leaderboard.png",
                    thresholds=[thr for thr, _rate in bands], pay=[rate for _thr, rate in bands])
    tiers = collections.Counter(LB.tier_of(r["customers"], [thr for thr, _ in bands])
                                for r in reps)
    log(f"[nds] team leaderboard: week {monday:%m/%d}-{asof:%m/%d}{' (final)' if final else ''}, "
        f"{len(reps)} rep(s), {sum(r['customers'] for r in reps)} customer(s), "
        f"{sum(r['lines'] for r in reps)} line(s), ${sum(r['revenue'] for r in reps):,.0f}; "
        f"by tier {dict(sorted(tiers.items(), reverse=True))}")
    return out


# Run-time switches (main() may set them from the command line). `tier_columns`:
# the Revenue Board's tier-bonus potential columns (Carlos 2026-11-14, "send
# it to me before sending it to the whole Slack" -> previewed, then "send
# this new revenue board on the text chains and slack moving forward") --
# ON since 11/14; `--tier-columns` is a no-op now, set False here to pull it.
FLAGS = {"tier_columns": True}


def tier_bands() -> list:
    """[(orders needed, $ per activated port line), ...] ascending --
    sow_rates.json rep_tier bands (Sean 10/19: 4 $30, 5-6 $50, 7-8 $75, 9+ $110)."""
    return [(int(a), float(b)) for a, b in sow_rates()["rep_tier"]["bands"]]


def tier_band_labels(bands=None) -> list:
    bands = bands or tier_bands()
    out = []
    for i, (thr, _rate) in enumerate(bands):
        nxt = bands[i + 1][0] if i + 1 < len(bands) else None
        if nxt is None:
            out.append(f"{thr}+ ORDERS")
        elif nxt - thr == 1:
            out.append(f"{thr} ORDERS")
        else:
            out.append(f"{thr}–{nxt - 1} ORDERS")
    return out


def tier_cells(n_orders: int, port_lines: int, bands=None) -> list:
    """The rep's right-side cells: an orders/lines count, then one cell per
    band -- reached-and-current '✓ $X now', reached-lower '✓', not yet
    '+N → $Y' (Y = rate × (today's port lines + N), one more line per order
    still needed, the floor of what that tier would pay)."""
    bands = bands or tier_bands()
    cells = [{"text": f"{port_lines}", "cls": "ct"}]      # orders ride the name badge
    reached = [thr for thr, _r in bands if n_orders >= thr]
    current = max(reached) if reached else None
    for thr, rate in bands:
        need = thr - n_orders
        if need <= 0:
            if thr == current:
                cells.append({"text": f"✓ ${rate * port_lines:,.0f} now", "cls": "now"})
            else:
                cells.append({"text": "✓", "cls": "ok"})
        else:
            cells.append({"text": f"+{need} → ${rate * (port_lines + need):,.0f}",
                          "cls": "one" if need == 1 else "far"})
    return cells


def revenue_tier_columns(cols, lines, monday: dt.date, i_od, i_rep, i_port, i_tn, i_spm,
                         log=print, double_days=None):
    """-> (headers, {rep: cells}, {rep: (orders, port lines)}) for the rep-tier week, the board's own
    Mon-Sun (Smart Circle's; Sun-Sat until 2026-12-10 -- line_revenue.tier_week): an order counts when it
    has a port line (sp.SPM Number distinct), a double-tier day counts it
    twice (double_tier.days), port lines = the rep's port lines on those
    orders. `double_days` = the double-tier days already read (a caller
    counting several weeks reads the inbox once); None = read them here."""
    sunday = monday + dt.timedelta(days=6)
    seed = sow_rates()["rep_tier"].get("double_days") or []
    if double_days is not None:
        dbl = set(double_days)
    else:
        try:
            from automations.nds_metrics import double_tier
            dbl = set(double_tier.days(seed, log=log))
        except Exception as e:  # noqa: BLE001
            dbl = set(seed)
            log(f"[nds] revenue tiers: double-tier days off the seed only ({type(e).__name__})")
    i_st = cols.find("dtr status", "spe.status")
    orders: Dict[str, dict] = {}        # rep -> {spm: order date}
    plines: Dict[str, int] = {}
    for r in lines:
        od = _parse_date(_c(cols, r, i_od))
        rep = _c(cols, r, i_rep)
        if not rep or od is None or not (monday <= od <= sunday):
            continue
        ported = bool(_c(cols, r, i_port)) or _c(cols, r, i_tn).lower() == "port"
        if not ported:
            continue
        spm = (_c(cols, r, i_spm) if i_spm is not None else "") or f"{rep}|{od}|{id(r)}"
        orders.setdefault(rep, {}).setdefault(spm, od)
        st = _c(cols, r, i_st).lower() if i_st is not None else ""
        if "cancel" in st or st == "disconnected":
            continue                    # never activates -> never earns the bonus (Tableau's "eligible" count)
        plines[rep] = plines.get(rep, 0) + 1
    bands = tier_bands()
    headers = ['PORT LINES<br><span class="dd">this week</span>'] + [
        f'{lab}<br><span class="dd">${int(rate)}/line</span>'
        for lab, (_thr, rate) in zip(tier_band_labels(bands), bands)]
    cells, counts = {}, {}
    for rep, spms in orders.items():
        n = sum(2 if od.isoformat() in dbl else 1 for od in spms.values())
        counts[rep] = (n, plines.get(rep, 0))
        cells[rep] = tier_cells(n, plines.get(rep, 0), bands)
    log(f"[nds] revenue tiers: week {monday:%m/%d}-{sunday:%m/%d}, {len(cells)} rep(s) with a port order, "
        f"{len(dbl)} double-tier day(s) known")
    return headers, cells, counts


def build_sales_metrics(cols, crew, today, log=print) -> Path:
    """#2 Sales Metrics — the D2D 'Metrics' view shot, scoped to Rafael
    Hidalgo (the office Carlos's crew sells under). A view screenshot can't
    slice to the crew, so this is RAF'S WHOLE OFFICE, said on the caption.
    Reuses office_metrics' per-day shot cache (every office's shot is
    captured in one session each morning); captures fresh only if today's
    isn't there yet."""
    import shutil
    from automations.office_metrics import metrics_shot as MS
    out = OUT_DIR / "nds_sales_metrics.png"
    shot = MS.cached_shot(MS.MAIN_OWNER)
    if shot is None:
        log("[nds] no cached Metrics shot yet today — capturing")
        shot = MS.capture(MS.MAIN_OWNER, out_dir=OUT_DIR,
                          filter_field=MS.DEFAULT_FILTER_FIELD,
                          headless=True)
    shutil.copyfile(shot, out)
    log(f"[nds] sales metrics shot: {Path(shot).name}")
    return out


_SOW = None


def sow_rates():
    global _SOW
    if _SOW is None:
        import json as _json
        _SOW = _json.loads((Path(__file__).parent
                            / "sow_rates.json").read_text())
    return _SOW


def price_order(ix, r) -> float:
    """One SaraPlus order priced on the ATT-D2D-OOF Schedule A at BASE COMP
    (Tier 3-3 — Carlos 2026-10-09: 'assume base comp for now'). OOF rates
    (this IS the OOF program; the export carries no IF/OOF flag). BYOD lines
    are priced as BYOD PORTS (ports dominate; the export doesn't split BYOD
    new vs port). Add-ons (Next Up / Unlimited / Protect) aren't in the
    export yet — stated on every board that shows these dollars."""
    sw = sow_rates()["wireless"]

    def _n(col):
        try:
            return max(0, int(float(_soh_cell(ix, r, col) or 0)))
        except ValueError:
            return 0

    port = _n("Port Line Count")
    byod = _n("BYOD Line Count")
    new = _n("New Line Count")
    upg = _n("Upgrade Line Count")
    port_nb = max(0, port - byod)
    byod_paid = min(byod, port) if port else byod
    return (port_nb * sw["port_nonbyod"]["OOF"]
            + byod_paid * sw["port_byod"]["OOF"]
            + max(0, byod - byod_paid) * sw["port_byod"]["OOF"]
            + new * sw["new_line"]
            + upg * sw["upgrade_voice"])


def build_activation_revenue(cols, crew, today, log=print) -> Path:
    """#5 Activation Revenue Overview -- $ per rep by activation week, priced
    per LINE the way the deposit pays (Carlos 2026-11-06: "price each
    individual line and add internet air"). Since 2026-12-10 off the order
    log, every line on his owner (log_revenue; Carlos: "it doesn't look like
    the total for week ending 12/6 is what the direct deposit showed"), a sale
    rung under someone else's login on its real seller like payroll moves it;
    SaraPlus is the backup."""
    from automations.nds_metrics import line_revenue
    day = OUT_DIR / f"nds_orderlog_{today.isoformat()}.csv"
    return line_revenue.build(None, today, OUT_DIR / "nds_activation_revenue.png",
                              log=log, res=activation_lines(cols, crew, today, log=log),
                              log_pulled=dt.datetime.fromtimestamp(day.stat().st_mtime) if day.exists() else None)


_ACT_LINES: list = []              # [(cols, today, result)]: both halves of the picture read the same lines


def activation_lines(cols, crew, today, log=print) -> dict:
    """line_revenue.prepare for the whole office, worked out once a run: every
    line priced and put in the week it pays -- the Activation Report counts
    them, the Revenue Overview adds up their $."""
    from automations.nds_metrics import line_revenue
    if not _ACT_LINES or _ACT_LINES[0][0] is not cols or _ACT_LINES[0][1] != today:
        lines = getattr(cols, "owner_lines", None) or crew
        _crew, lines, _rules = sold_under_lines(cols, crew, lines, log=log)
        _ACT_LINES[:] = [(cols, today, line_revenue.prepare(load_soh_everyone(log=log), today, log=log, tableau=(cols, lines)))]
    return _ACT_LINES[0][2]


def activation_lines_back(cols, crew, today, days: int = 14, log=print) -> dict:
    """The same lines priced as of `days` earlier, so its 'last' / 'this' are
    the two weeks before activation_lines' -- the four-week team boards
    (Carlos 2026-12-14: "lets do four weeks like verizon does"). Off the order
    log only: SaraPlus's backup count keeps no history."""
    from automations.nds_metrics import line_revenue, log_revenue
    now = activation_lines(cols, crew, today, log=log)
    if now.get("source") != "log":
        raise RuntimeError("the four-week team boards need the order log")
    lines = getattr(cols, "owner_lines", None) or crew
    _crew, lines, _rules = sold_under_lines(cols, crew, lines, log=lambda *_a, **_k: None)
    return log_revenue.compute(cols, lines, today - dt.timedelta(days=days),
                               double_days=now.get("double_days"),
                               logins=getattr(cols, "owner_lines", None),
                               protect=line_revenue.load_protect(today, log=lambda *_a, **_k: None))


def stack_pictures(paths, out: Path, gap: int = 24) -> Path:
    """The pictures one under the other on white, each centred, `gap` px
    apart. A transparent edge is flattened onto white, never black."""
    from PIL import Image
    parts = []
    for p in paths:
        im = Image.open(p)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            flat = Image.new("RGB", im.size, (255, 255, 255))
            flat.paste(im, mask=im.split()[-1])
            im = flat
        parts.append(im.convert("RGB"))
    w = max(im.width for im in parts)
    h = sum(im.height for im in parts) + gap * (len(parts) - 1)
    canvas = Image.new("RGB", (w, h), (255, 255, 255))
    y = 0
    for im in parts:
        canvas.paste(im, ((w - im.width) // 2, y))
        y += im.height + gap
    canvas.save(out)
    return out


def build_activation_combined(cols, crew, today, log=print) -> Path:
    """#5 + #6 as ONE picture (Carlos 2026-11-27: "can 5 & 6 be one
    screenshot?"): the Activation Report Overview on top, the Activation
    Revenue Overview under it (both off the order log since 2026-12-10, the
    same lines counted and priced).
    Each is still drawn by its own builder. If one fails, the other posts
    alone; if both fail, the section is skipped."""
    pics, errs = [], []
    for name, fn in (("overview", build_activation_overview),
                     ("revenue", build_activation_revenue)):
        try:
            pics.append(fn(cols, crew, today, log=log))
        except Exception as e:  # noqa: BLE001 -- the other half still posts
            errs.append(f"{name}: {type(e).__name__}: {e}")
            log(f"[nds] activation {name} FAILED, the combined picture goes "
                f"without it: {type(e).__name__}: {e}")
    if not pics:
        raise RuntimeError("; ".join(errs))
    out = stack_pictures(pics, OUT_DIR / "nds_activation_combined.png", gap=48)
    log(f"[nds] activation combined: {len(pics)} picture(s) -> {out.name}")
    return out


def build_team_activation_week(cols, crew, today, log=print) -> Path:
    """The Activation Report + Revenue Overview by TEAM (Carlos 2026-12-14,
    over the per-rep picture: "lets do one like this by teams. make it and
    show me first"): the same lines counted and priced (activation_lines),
    summed by each rep's Team on the NDS Sales Board (team_activation.
    build_week). ON_REQUEST: `--only team_activation_week`."""
    from automations.nds_metrics import team_activation as TA
    day = OUT_DIR / f"nds_orderlog_{today.isoformat()}.csv"
    # four weeks, $ (lines) in one table (Carlos 2026-12-14, team_activation.build_week4)
    return TA.build_week4(activation_lines(cols, crew, today, log=log),
                          activation_lines_back(cols, crew, today, log=log), today,
                          OUT_DIR / f"nds_team_activation_week_{today.isoformat()}.png",
                          log_pulled=dt.datetime.fromtimestamp(day.stat().st_mtime) if day.exists() else None,
                          log=log)


def build_team_rep_activation(cols, crew, today, log=print) -> list:
    """Each team's reps, a picture a team -- small teams share one (Carlos
    2026-12-14: "lets do a screen shot for each team and have it show their
    activations by rep with the toals. if teams are small put them
    together"): the per-rep picture's own lines and $ (activation_lines) cut
    by board Team (team_activation.build_team_pages). ON_REQUEST:
    `--only team_rep_activation`."""
    from automations.nds_metrics import team_activation as TA
    day = OUT_DIR / f"nds_orderlog_{today.isoformat()}.csv"
    # four weeks, $ (lines) in one table (Carlos 2026-12-14, team_activation.build_team_pages4)
    return TA.build_team_pages4(activation_lines(cols, crew, today, log=log),
                                activation_lines_back(cols, crew, today, log=log), today, OUT_DIR,
                                log_pulled=dt.datetime.fromtimestamp(day.stat().st_mtime) if day.exists() else None,
                                log=log)


def build_nds_tracker(cols, crew, today, log=print) -> Path:
    """`--only nds_tracker` (previews, by-hand posts): today's highlighted
    NDS Tracker downloaded from the Country Trackers thread. The morning run
    never calls this: post_thread copies the tracker at its slot
    (AT_POST_TIME, tracker_copy)."""
    from automations.nds_metrics import tracker_copy
    return tracker_copy.fetch(today, log=log)


def build_owner_leaders(cols, crew, today, log=print) -> list:
    """`--only owner_leaders` (previews): today's owners' leaderboard pictures,
    as Lucy 2 drew them for the PDF (owner_leaders.deliver). The morning run
    never calls this: post_thread copies them at their slot (AT_POST_TIME)."""
    from automations.nds_metrics import owner_leaders
    paths = owner_leaders.todays_pictures(today)
    if not paths:
        raise RuntimeError("no owners' leaderboards drawn today -- "
                           "rerun nds_metrics_probe --owner-leaders ... on Lucy 1")
    return paths


def build_activation_by_week(cols, crew, today, log=print) -> Path:
    """Activation rate by Mon-Sun week ending, the last 6 weeks since NDS
    started, newest on the left (Carlos 2026-11-06; 6 + newest-left since
    2026-12-06) -- activation_by_week.py. Every rep's sales since 2026-12-17,
    each under its real seller (everyones_lines says why)."""
    from automations.nds_metrics import activation_by_week as AW
    from automations.nds_metrics import order_log_tab
    soh = load_soh_everyone(log=log)
    if not soh:
        raise RuntimeError("activation by week needs the SaraPlus relay")
    # Carlos 2026-11-15: the tab's Not saveable lines leave the pending row
    # for their own "not saveable" row (order_log_tab.not_saveable_marks:
    # None when the tab can't be read -> the row stays blank)
    try:
        marks = order_log_tab.not_saveable_marks(log=log)
    except Exception as e:  # noqa: BLE001 -- the board never waits on the tab
        log("[nds] act-week: Not saveable marks skipped (%s: %s)" % (type(e).__name__, str(e)[:120]))
        marks = None
    rules = sold_under_lines(cols, crew, crew, log=lambda *_a, **_k: None)[2]
    return AW.build(soh, today, OUT_DIR / "nds_activation_by_week.png", log=log, marks=marks,
                    rules=rules, on_list=getattr(cols, "on_list", None))


def build_activation_by_week_tableau(cols, crew, today, log=print) -> Path:
    """The Tableau twin of #activation_by_week, posted right after it (Carlos
    2026-11-13: "can you make a tableau version and post both always") --
    activation_by_week.build_tableau off this run's order-log pull."""
    from automations.nds_metrics import activation_by_week as AW
    from automations.nds_metrics import owner_weeks as OW
    path = OUT_DIR / f"nds_orderlog_{today.isoformat()}.csv"
    pulled_at = (dt.datetime.fromtimestamp(path.stat().st_mtime)
                 if path.exists() else None)
    # the by-team board's own lines and its rule for a line AT&T is late on
    lines, _moved = OW.live_lines(cols, everyones_lines(cols, crew, log=lambda *_a, **_k: None),
                                  log=log, label="Carlos's crew")
    return AW.build_tableau(cols, lines, today,
                            OUT_DIR / "nds_activation_by_week_tableau.png",
                            pulled_at=pulled_at, log=log, on_list=getattr(cols, "on_list", None))


def build_activation_by_team(cols, crew, today, log=print) -> Path:
    """The last 6 weeks' activation rate by TEAM (Carlos 2026-12-14: "Do a 6
    week activation board by teams and post on the nDS metrics thread") --
    team_activation.build off this run's order-log pull; teams off the NDS
    Sales Board (read only). ON_REQUEST: `--only activation_by_team`."""
    from automations.nds_metrics import team_activation as TA
    path = OUT_DIR / f"nds_orderlog_{today.isoformat()}.csv"
    pulled_at = (dt.datetime.fromtimestamp(path.stat().st_mtime)
                 if path.exists() else None)
    return TA.build(cols, crew, today,
                    OUT_DIR / f"nds_activation_by_team_{today.isoformat()}.png",
                    pulled_at=pulled_at, log=log)


def build_rep_tiers_shot(cols, crew, today, log=print) -> Path:
    from automations.nds_metrics import tableau_shots as TS
    return TS.capture("rep_tiers", OUT_DIR, log=log)


def build_top_reps_shot(cols, crew, today, log=print) -> Path:
    from automations.nds_metrics import tableau_shots as TS
    return TS.capture("top_reps", OUT_DIR, log=log)


def build_team_tree(cols, crew, today, log=print) -> Path:
    """The 6am NDS team tree rides the 7:30 thread (Carlos 2026-10-28:
    post it "in the NDS metrics thread every morning instead of just on
    the Aplayers" — the A-Players 6am post stays). The team_tree agent
    renders on this same machine; only TODAY's render is ever posted, a
    stale file is an honest skip."""
    # ALWAYS render our own copy into our own file. Sharing the agent's
    # team_tree.png is what posted the VERIZON tree here on 2026-10-28
    # (the agent's second leg overwrote it) — a file nobody else writes
    # can't go stale or get swapped.
    from automations.team_tree import run as TT
    week, reps, roots, scheduled = TT.build(today)
    html = OUT_DIR / "nds_team_tree.html"
    png = OUT_DIR / f"nds_team_tree_{today.isoformat()}.png"
    html.write_text(TT.render_html(week, reps, roots, scheduled),
                    encoding="utf-8")
    TT.render_png(html, png)
    log(f"[nds] team tree rendered fresh: week {week!r}, {len(reps)} reps, "
        f"{png.stat().st_size:,}b")
    return png


def build_pct_on_board(cols, crew, today, log=print) -> Path:
    """The NDS Sales Board tab's "% on the Board" block (Carlos 2026-10-24).
    Ignores the Tableau pull — it shoots the Sheet. From Tuesday the live
    week; Monday the week that just closed, off a rewound copy (the 05:15 roll
    has already emptied the live board -- board_shots.week_tab; Carlos
    2026-12-14: "I want last weeks final numbers on Monday")."""
    from automations.nds_metrics import board_shots
    from automations.sales_boards.pct_block import render_pct_block
    with board_shots.week_tab(today, log=log) as tab:
        return board_shots.retry_export(
            render_pct_block, tab, OUT_DIR / f"nds_pct_on_board_{today.isoformat()}.png", log=log)


def build_teams_board(cols, crew, today, log=print) -> Path:
    """The NDS Sales Board tab's "Teams — Current Week" box (Carlos
    2026-11-19: "Send a screenshot of the teams board on the NDS metrics
    thread and as text message to the Aplayer and leaders chat"). Shoots the
    live Sheet like pct_on_board; the box ranks its own rows by Apps, and its
    'Unaccounted For' row stays on the board (Carlos 2026-12-11). Every
    morning in the thread and the Morning Reports PDF; its own text only when
    he asks (TEXT_WHEN_NAMED)."""
    from automations.nds_metrics import board_shots
    from automations.sales_boards.teams_box import render_teams_box
    # Monday: last week's final, off a rewound copy (board_shots.week_tab)
    with board_shots.week_tab(today, log=log) as tab:
        return board_shots.retry_export(
            render_teams_box, tab, OUT_DIR / f"nds_teams_board_{today.isoformat()}.png", log=log)


def build_teams_last_week(cols, crew, today, log=print) -> Path:
    """The Teams box as it stood LAST week (Carlos 2026-11-23, a Monday:
    "send a screenshot of the team totals for last week on there"). By
    Monday the board has rolled, so the box is rebuilt from the rep rows'
    Last Wk column (sales_boards.teams_box.render_last_week) -- the live
    board is only read. ON_REQUEST, thread only (not texted)."""
    from automations.sales_boards.teams_box import render_last_week
    return render_last_week(
        "NDS Sales Board",
        OUT_DIR / f"nds_teams_last_week_{today.isoformat()}.png", log=log)


def build_nds_new_starts(cols, crew, today, log=print) -> Path:
    """NDS new starts for this week, name + orientation date, off the Vantura
    Daily Update (Carlos 2026-12-14: "Just the name and the orientation date.
    Post on the NDS metrics thread"). ON_REQUEST, thread only."""
    from automations.nds_metrics import new_starts
    return new_starts.build(today, OUT_DIR / f"nds_new_starts_{today.isoformat()}.png", log=log)


def build_day_board(cols, crew, today, log=print) -> Path:
    """Yesterday's board cut (Carlos 2026-10-28) — see board_shots."""
    from automations.nds_metrics import board_shots
    png = board_shots.render(today, OUT_DIR, log=log)["day"]
    if png is None:
        raise RuntimeError("nobody has a number for yesterday")
    return png


def build_week_board(cols, crew, today, log=print) -> Path:
    """Week-to-date board cut (Carlos 2026-10-28) — see board_shots."""
    from automations.nds_metrics import board_shots
    return board_shots.render(today, OUT_DIR, log=log)["week"]


def build_customer_churn(cols, crew, today, log=print) -> Path:
    """The NDS CHURN tab (automations.nds_churn, written 06:00) as one
    picture -- the B2B thread's #6 Customer Churn remade for NDS (Carlos
    2026-11-09): the box, the tier charts, the three rolloff tables
    (wireless non-BYOD / BYODs / Air, since 11/15) and the per-rep list,
    framed by nds_churn.sheet.report_range. Shot off the live sheet like
    pct_on_board; a missing tab is an honest skip."""
    from automations.nds_churn import sheet as NCS
    from automations.recruiting_report.fill import open_by_key, worksheet_ci
    from automations.vantura_churn import shot
    ws = worksheet_ci(open_by_key(NCS.SHEET_ID), NCS.TAB)
    out = OUT_DIR / f"nds_customer_churn_{today.isoformat()}.png"
    return shot.render(ws, out, NCS.report_range(ws))


# Sections that BUILD (so --only/--dm previews work) but never post to the
# thread (Carlos 2026-10-29: "dont send the override tree on the nds thread
# yet") — move a sid out of here when he says go. customer_churn was held
# here 2026-11-09 (preview DM'd) and released 2026-11-10 (Carlos: "you didnt
# post the churn screenshot this morning") — it posts daily now.
# team_leaderboard was held here the morning it was made (Carlos 2026-12-14:
# "include this in the morning file") and released the same day ("can you
# also send on the nds metrics thread now for last week and then every
# morning") -- it posts daily now, and is still texted into the PDF.
HELD_FROM_THREAD = {"override_board"}
POST_GAP_SECONDS = 2.5          # between thread uploads, so they land in order
# Carlos 2026-11-11 ("I just don't like this order log in general that gets
# sent out. Let's go ahead and just cancel it"): the crew's Order Log
# workbook is neither built nor posted any more. Its builder stays for a
# one-off preview (`--only order_log --dm U...`); never the thread. The
# 'NDS Order Log' TAB on the Vantura board is a different thing and still
# refreshes every morning (order_log_tab.refresh).
# Carlos 2026-11-27: "11 lets stop sending on this thread and stop sending via
# text" (churn_rates: out of the thread AND off TEXT_SECTIONS) and "15 stop
# sending" (pending_orders). Same day: "can 5 & 6 be one screenshot?" -- the
# two activation overviews now post as ONE picture (activation_combined), so
# their separate sections retire. Every builder stays for a one-off preview
# (`--only churn_rates --dm U...`); a RETIRED section can never post.
# Carlos 2026-12-14 ("lets have these replace the ones we currently send
# starting tomorrow. Add to the morning file and on the nds metrics thread"):
# activation_combined (the per-rep Activation Report + Revenue Overview) gives
# way to the four-week team boards, team_activation_week + team_rep_activation.
RETIRED = {"order_log", "churn_rates", "pending_orders",
           "activation_overview", "activation_revenue", "activation_combined"}
# Sent when Carlos asks, not every morning: built only when named by --only,
# and then `--post` puts it in today's thread (and on the text chains when it
# is in TEXT_SECTIONS) like any other board. `rerun nds_metrics --only
# teams_board --post`. Take a sid out of here to make it a daily section.
# Carlos 2026-12-09 ("include this screenshot every morning in the NDS
# metrics thread"): teams_board is a morning section now -- see TEXT_WHEN_NAMED.
# + activation_by_team (Carlos 2026-12-14: "Do a 6 week activation board by
# teams and post on the nDS metrics thread") -- posted that day by hand.
# + team_activation_week (Carlos 2026-12-14: "lets do one like this by teams.
# make it and show me first") -- the Activation Report + Revenue Overview by team.
# + team_rep_activation (same day: "lets do a screen shot for each team and
# have it show their activations by rep with the toals").
# team_activation_week / team_rep_activation were here the day they were made
# and became morning sections the same day (see RETIRED: activation_combined);
# so did activation_by_team (Carlos 2026-12-14: "i like this one too so lets
# add it to the nds metrics thread and the morning file").
ON_REQUEST = {"teams_last_week", "nds_new_starts"}
# Sections that are not BUILT with the others: post_thread fetches them at
# their own slot. nds_tracker (Carlos 2026-11-27) is the highlighted NDS
# Tracker copied out of the Country Trackers thread (tracker_copy), which can
# land hours after the morning build. `--only nds_tracker` builds it like any
# other section (for --dm previews).
# + owner_leaders (Carlos 2026-12-14: "this team leads board can you also send
# on the nds metrics thread now for last week and then every morning"):
# Khalil's, Colten's and Jairo's Team Leaderboards, drawn on Lucy 2 when Lucy 1
# hands over their numbers (owner_leaders.deliver, ~6am for the PDF). Posted
# at its slot if the pages are already drawn; pages drawn after the thread
# opened post themselves at the end (owner_leaders.copy_to_thread).
AT_POST_TIME = {"nds_tracker", "owner_leaders"}
# Which module copies each AT_POST_TIME section into the thread
# (copy_to_thread(today, client=, log=, force=) -> 'posted' | 'already' | ...).
AT_POST_TIME_COPIER = {"nds_tracker": "tracker_copy",
                       "owner_leaders": "owner_leaders"}


def thread_sections():
    """The sections the morning thread lists and posts."""
    from automations.nds_metrics import sara_orderlog
    out = HELD_FROM_THREAD | RETIRED | ON_REQUEST | (set() if sara_orderlog.on() else SARA_ONLY)
    return [sec for sec in SECTIONS if sec[0] not in out]


def postable_sections():
    """What --post may put in the thread: the morning sections plus an
    ON_REQUEST one that was built (it is only ever built when named)."""
    return [sec for sec in SECTIONS if sec[0] not in HELD_FROM_THREAD | RETIRED]

# Posting order = this order (Carlos 2026-11-14: "Lets move 16 and 17 to be
# after 12, number 3 can be last, number 6 can be 2nd to last"): boards,
# activation reports, the churn boards together, rankings, then the Team Tree
# and the Knocks Board close the thread. 2026-11-27: 5+6 one picture, Churn
# Rates and Pending Orders out, the NDS Tracker in after the Top 50.
SECTIONS = [
    ("day_board", "\U0001F3C6", "NDS Sales Board — Yesterday",
     build_day_board),
    ("week_board", "\U0001F4C5", "NDS Sales Board — Week to Date",
     build_week_board),
    ("revenue_board", "\U0001F4B0", "NDS Revenue Board",
     build_revenue_board),
    # Carlos 2026-12-14: the Team Leaderboard (reps in tier sections,
    # customers / lines / revenue). In the thread and a page of the Morning
    # Reports PDF (TEXT_SECTIONS texts it into the file).
    ("team_leaderboard", "\U0001F3C6", "NDS Team Leaderboard",
     build_team_leaderboard),
    # Carlos 2026-12-14: Khalil's, Colten's and Jairo's leaderboards right
    # after his -- one reply, a picture per owner (AT_POST_TIME).
    ("owner_leaders", "\U0001F3C6", "Owners — Team Leaderboards",
     build_owner_leaders),
    # Carlos 2026-10-24: the Sales Board tab's "% on the Board" block, every
    # morning once the board is filled (vantura_slack_sales fills it at 5:00,
    # this thread posts 7:30). Verizon's copy rides the 5:10 sales_boards run.
    ("pct_on_board", "\U0001F4CA", "NDS % On Board",
     build_pct_on_board),
    # Carlos 2026-11-19: the same tab's "Teams — Current Week" box. Every
    # morning in the thread since 2026-12-09; texted only when named
    # (`--only teams_board --post`, TEXT_WHEN_NAMED).
    ("teams_board", "\U0001F465", "NDS Teams Board",
     build_teams_board),
    # Carlos 2026-11-23: last week's team totals, rebuilt off the rep rows'
    # Last Wk column. ON_REQUEST: `--only teams_last_week` (base_args post).
    ("teams_last_week", "\U0001F465", "NDS Teams — Last Week",
     build_teams_last_week),
    # Carlos 2026-12-14: this week's NDS new starts, name + orientation date.
    # ON_REQUEST: `--only nds_new_starts` (base_args post).
    ("nds_new_starts", "\U0001F195", "NDS New Starts — This Week",
     build_nds_new_starts),
    # sales_metrics: REMOVED (Carlos 2026-10-21: "remove the sales metrics")
    # — the old shot was the D2D Metrics view filtered to RAF's office.
    # Carlos 2026-11-27 ("can 5 & 6 be one screenshot?"): the Activation
    # Report Overview with the Activation Revenue Overview under it.
    ("activation_combined", "\U0001F4B5",
     "NDS Activation Report + Revenue Overview", build_activation_combined),
    # Carlos 2026-12-14: the same two tables by team (ON_REQUEST).
    ("team_activation_week", "\U0001F4B5",
     "NDS Activation Report + Revenue Overview — by Team", build_team_activation_week),
    # ... and each team's reps, a picture a team (ON_REQUEST).
    ("team_rep_activation", "\U0001F4B5",
     "NDS Activation Report + Revenue Overview — Each Team", build_team_rep_activation),
    ("activation_by_rep", "\U0001F4C8", "NDS Activation Rate by Rep",
     build_activation_png),
    # Carlos 2026-11-06: activation rate per Mon-Sun WEEK ENDING, the last 5
    # weeks since NDS started, off SaraPlus per-line statuses.
    ("activation_by_week", "\U0001F4C6", "NDS Activation Rate by Week Ending",
     build_activation_by_week),
    ("activation_by_week_tableau", "\U0001F4C6", "NDS Activation Rate by Week Ending (Tableau)",
     build_activation_by_week_tableau),
    # Carlos 2026-12-14: the same 6 weeks by team (NDS Sales Board teams).
    ("activation_by_team", "\U0001F4C6", "NDS Activation Rate by Week Ending — by Team",
     build_activation_by_team),
    # Carlos 2026-11-09: the B2B thread's Customer Churn picture, remade --
    # the NDS CHURN tab (nds_churn, 06:00) as one shot. In the thread daily
    # since 2026-11-10. The other two churn boards follow it (11/14).
    ("customer_churn", "\U0001F43A", "NDS Customer Churn",
     build_customer_churn),
    ("churn_by_rep", "\U0001F4C9", "NDS Churn by Rep",
     build_churn_by_rep_png),
    # Carlos 2026-12-15, a SaraPlus morning only (SARA_ONLY).
    ("office_churn", "\U0001F43A", "NDS Wireless Churn", build_office_churn),
    # Carlos 2026-11-07: the Tableau "Order Tiered Bonus - Rep Ranking" view
    # filtered to his owner (posted on B2B before, never on NDS) and the
    # workbook's "Top 100 Reps View" (top 50), every morning.
    ("rep_tiers", "\U0001F3C5", "NDS Rep Tiered Ranking (this week)",
     build_rep_tiers_shot),
    ("top_reps", "\U0001F3C6", "NDS Top 50 Reps", build_top_reps_shot),
    # Carlos 2026-11-27: the highlighted NDS Tracker from the Country Trackers
    # thread (AT_POST_TIME; a late one lands at the end, tracker_copy).
    ("nds_tracker", "\U0001F4E1", "NDS Tracker", build_nds_tracker),
    ("team_tree", "\U0001F333", "NDS Team Tree",
     build_team_tree),
    ("knocks_final", "\U0001F6AA", "NDS Knocks Board — Day Prior",
     build_knocks_final),
    # Held / retired (never listed or posted; see HELD_FROM_THREAD, RETIRED):
    ("override_board", "\U0001FA9C", "NDS Leader Overrides",
     build_override_board),
    ("order_log", "\U0001F4C4", "NDS Order Log", build_order_log),
    # Retired 2026-11-27, builders kept for --only/--dm previews:
    ("activation_overview", "\U0001F4B5", "NDS Activation Report Overview",
     build_activation_overview),
    ("activation_revenue", "\U0001F4B0", "NDS Activation Revenue Overview",
     build_activation_revenue),
    ("churn_rates", "\U0001F4C9", "NDS Churn Rates",
     build_churn_rates_png),
    ("pending_orders", "⏳", "NDS Pending Orders", build_pending_png),
]


# ---------------------------------------------------------------- post ----

def _state_path(today: dt.date) -> Path:
    return OUT_DIR / f"thread_{today.isoformat()}.json"


def thread_header(today: dt.date) -> str:
    """The parent message that opens the day's thread. Lucy 1 finds the
    thread by this text to post the owners' tables (owner_weeks.todays_thread_ts)."""
    return f"NDS Metrics — {today.strftime('%B %d, %Y')}"


# Sections that ALSO go out as a text the moment they hit the thread (Carlos
# 2026-11-14, the churn rolloff shot: "texted every single morning in the B2B
# leaders text chain and the A-players text chain right after you get it for
# the NDS metrics thread"). Routing lives in b2b_dispositions.config.TEXT_ROUTES
# under (TEXT_CAMPAIGN, "nds_" + sid); empty that list to stop the text.
# + churn_rates / churn_by_rep (Carlos 2026-11-14: "Every morning after these
# two are created, let's also send these on the same text chains").
# + revenue_board (Carlos 2026-11-14, after the tier-columns preview: "send
# this new revenue board on the text chains and slack moving forward").
# + teams_board (Carlos 2026-11-19: "and as text message to the Aplayer and
# leaders chat") -- ON_REQUEST, so it only texts when he asks for the board.
# - churn_rates (Carlos 2026-11-27: "stop sending on this thread and stop
# sending via text"; its route is gone from TEXT_ROUTES too).
# + activation_combined (Carlos 2026-12-10: "let's add that into the morning
# thread that you sent on the A players and the B2B leaders text chain in that
# file that you send") -- a page of the Morning Reports PDF, never its own text
# unless it lands after the PDF went (text_bundles.store.late_send).
# day_board / week_board / pct_on_board / teams_board are pages of that PDF too
# (Carlos 2026-12-11), but not from here: text_bundles.run.board_pages picks
# their pictures up from OUT_DIR as the PDF goes, so a re-post in the thread
# never texts them.
# + team_leaderboard (Carlos 2026-12-14) -- a page of the Morning Reports PDF.
# - activation_combined + team_activation_week + team_rep_activation (Carlos
# 2026-12-14: the four-week team boards replace it in the file and the thread).
# + activation_by_team (same day: the 6-week activation rate by team).
# + office_churn (Carlos 2026-12-15) -- takes the owners' Wireless Churn page's place in the file on a SaraPlus
# morning; Lucy 1's table replaces it there when Tableau is back.
TEXT_SECTIONS = {"customer_churn", "churn_by_rep", "revenue_board",
                 "teams_board", "team_leaderboard", "office_churn",
                 "team_activation_week", "team_rep_activation", "activation_by_team"}
# In the thread every morning, but TEXTED only on a run that names it with
# --only (Carlos 2026-12-09 asked for the morning thread, not a daily text;
# 11/19's "and as text message to the Aplayer and leaders chat" was the
# on-request board).
TEXT_WHEN_NAMED = {"teams_board"}
TEXT_CAMPAIGN = "NDS METRICS"


def _text_section(sid, title, paths, today, log=print, headings=None) -> bool:
    """Hand the section's picture to the Lucy 2 poller through the
    b2b_dispositions manifest + local text outbox (the identity with the
    Messages grant) -- the same path nds_oof's boards take. Never raises:
    the thread matters more than the text."""
    try:
        from automations.b2b_dispositions import text_post as tp
        from automations.b2b_dispositions import run as bd_run
        from automations.day_orchestrator import text_outbox as tob
        kind = "nds_" + sid
        when = f"{today.strftime('%B')} {today.day}"
        from automations.nds_metrics import sara_orderlog
        if sara_orderlog.on():
            when += " (SaraPlus)"
        # `headings` = one per picture (team_activation.Pages): the morning
        # file gives each its own page under its own heading, a line each.
        spec = {"kind": kind,
                "title": ("\n".join(f"{h} — {when}" for h in headings) if headings
                          else f"{title} — {when}"),
                "by_campaign": {TEXT_CAMPAIGN: [str(p) for p in paths]}}
        if not tp.spec_has_routes(spec):
            log(f"[nds] text: no route for {TEXT_CAMPAIGN}/{kind} -- not queued")
            return False
        out_dir = bd_run.OUTPUT_DIR / today.isoformat()
        mp = tp.write_manifest(spec, out_dir, f"{kind}-{dt.datetime.now().strftime('%H%M')}")
        tob.drop(mp, by="nds_metrics", day=today.isoformat())
        log(f"[nds] text: outbox {mp.name} ({sid})")
        return True
    except Exception as e:  # noqa: BLE001
        log(f"[nds] text {sid} FAILED (thread unaffected): {type(e).__name__}: {e}")
        return False


def text_sections(artifacts, today, state, log=print, force: bool = False,
                  named=()) -> None:
    """Queue the text for every TEXT_SECTIONS picture built today, once per
    day (state['texted']); --force re-texts. A TEXT_WHEN_NAMED one only when
    `named` (the run's --only list) names it."""
    titles = {s: (e, t) for s, e, t, _fn in SECTIONS}
    texted = state.setdefault("texted", [])
    for sid in sorted(TEXT_SECTIONS):
        if sid in TEXT_WHEN_NAMED and sid not in (named or ()):
            continue
        path = artifacts.get(sid)
        if not path or (sid in texted and not force):
            continue
        heads = getattr(path, "headings", None)
        paths = list(path) if isinstance(path, (list, tuple)) else [path]
        _emoji, title = titles.get(sid, ("", sid))
        kw = {"headings": heads} if heads else {}
        if _text_section(sid, title, paths, today, log=log, **kw) and sid not in texted:
            texted.append(sid)


def _post_at_slot(sid, client, today, sp: Path, state: dict, log=print,
                  force: bool = False) -> dict:
    """An AT_POST_TIME section, fetched now (nds_tracker: copied out of the
    Country Trackers thread if it has posted, tracker_copy; owner_leaders: the
    owners' pages if Lucy 2 has drawn them, owner_leaders). The state file is
    written first, because the copier reads and updates it under its lock,
    and read back after. A failure never sinks the thread."""
    sp.write_text(json.dumps(state))
    try:
        import importlib
        copier = importlib.import_module("automations.nds_metrics."
                                         + AT_POST_TIME_COPIER[sid])
        res = copier.copy_to_thread(today, client=client, log=log, force=force)
        log(f"[nds] {sid}: {res}")
        if res == "posted":
            time.sleep(POST_GAP_SECONDS)
    except Exception as e:  # noqa: BLE001
        log(f"[nds] {sid} FAILED (thread unaffected): {type(e).__name__}: {e}")
    return json.loads(sp.read_text()) if sp.exists() else state


def thread_contents(artifacts) -> str:
    """The thread's first reply: what is in it. When Tableau is down (--from-sara, Carlos 2026-12-15) it says so,
    and which boards are still waiting for it."""
    from automations.nds_metrics import sara_orderlog
    secs = thread_sections()
    if not sara_orderlog.on():
        return "In this thread:\n" + "\n".join(f"{emoji} {title}" for _id, emoji, title, _fn in secs)
    here = [s for s in secs if s[0] in artifacts]
    wait = [s for s in secs if s[0] not in artifacts and s[0] in TABLEAU_ONLY | AT_POST_TIME]
    # Lucy 1 posts these two in here at 9:00; SaraPlus only shows Carlos's own office
    wait += [("", "\U0001F4C5", "Owners — Activation Rate by Week Ending", None),
             ("", "\U0001F43A", "Owners — Wireless Churn", None)]
    return ("*Tableau is down this morning. These boards run on SaraPlus and get redone here when Tableau is back.*\n\n"
            "In this thread:\n" + "\n".join(f"{emoji} {title}" for _id, emoji, title, _fn in here)
            + ("\n\nWaiting on Tableau:\n" + "\n".join(f"{emoji} {title}" for _id, emoji, title, _fn in wait) if wait else ""))


def _redo_from_tableau(client, ts, sp: Path, state: dict, artifacts, today, log=print) -> None:
    """Tableau is back on a day whose boards went out off SaraPlus (Carlos 2026-12-15: "Once Tableau is up and
    running, redo everything"): say so in the thread and let each of those boards post and text again. Nothing is
    deleted. The texts go into the morning file (reopened), not one by one: send it once the last page is in --
    `rerun text_bundles --bundle morning --send --final --note ...`."""
    again = [sid for sid in state["from_sara"] if artifacts.get(sid)]
    if not again:
        return
    client.chat_postMessage(channel=CHANNEL[1], thread_ts=ts,
                            text="*Tableau is back. The boards below are redone from Tableau and replace the SaraPlus "
                                 "ones above.*")
    state["posted"] = [x for x in state.get("posted", []) if x not in again]
    state["texted"] = [x for x in state.get("texted", []) if x not in again]
    state["from_sara"] = [x for x in state["from_sara"] if x not in again]
    sp.write_text(json.dumps(state))
    try:
        from automations.text_bundles import store
        log("[nds] " + store.reopen("morning", today))
    except Exception as e:  # noqa: BLE001 -- the thread still gets them; the pages then text alone
        log(f"[nds] morning file not reopened ({type(e).__name__}: {str(e)[:100]})")
    log(f"[nds] redo from Tableau: {', '.join(again)}")


UPLOAD_WAITS = (10, 30)         # seconds before the 2nd and the 3rd try of a board Slack did not take


def _slack_blip(e: Exception) -> bool:
    """A call that hung or was cut off (worth another try), not one Slack refused."""
    import http.client
    if isinstance(e, FileNotFoundError):
        return False
    if isinstance(e, (OSError, http.client.HTTPException)):     # timeouts, resets, DNS, half an answer
        return True
    code = getattr(getattr(e, "response", None), "status_code", None)
    return isinstance(code, int) and (code == 429 or code >= 500)


def _landed(client, ts, paths, since: float) -> Optional[bool]:
    """Is this upload in the thread after all? One cut off at its last step can
    still have posted. None = the thread could not be read."""
    names = {Path(p).name for p in paths}
    try:
        msgs = client.conversations_replies(channel=CHANNEL[1], ts=ts, limit=200).get("messages") or []
    except Exception:  # noqa: BLE001
        return None
    return any(float(m.get("ts") or 0) >= since and names & {f.get("name") for f in m.get("files") or []}
               for m in msgs)


def _upload_board(client, ts, sid, comment: str, paths, log=print) -> bool:
    """One board into the thread, tried again when Slack hangs. The thread is
    read before every retry, so a board that made it is never posted twice."""
    since = time.time() - 15                                    # Slack's clock against this one
    for wait in (0,) + UPLOAD_WAITS:
        if wait:
            time.sleep(wait)
            there = _landed(client, ts, paths, since)
            if there:
                log(f"[nds] {sid}: it was in the thread after all")
                return True
            if there is None:
                log(f"[nds] {sid}: the thread could not be read -- not sent again blind")
                continue
        try:
            client.files_upload_v2(
                channel=CHANNEL[1], thread_ts=ts, initial_comment=comment,
                file_uploads=[{"file": str(pp), "filename": Path(pp).name} for pp in paths])
            return True
        except Exception as e:  # noqa: BLE001 -- one board never sinks the rest
            log(f"[nds] {sid}: Slack did not take it ({type(e).__name__}: {str(e)[:160]})")
            if not _slack_blip(e):
                return False
    return bool(_landed(client, ts, paths, since))


def _open_thread(client, artifacts, today, sp: Path, state: dict, say: str, log=print) -> dict:
    """Today's thread: opened once a day, then extended. -> its state."""
    from automations.nds_metrics import sara_orderlog
    ts = state.get("ts")
    if ts and state.get("from_sara") and not sara_orderlog.on():
        _redo_from_tableau(client, ts, sp, state, artifacts, today, log=log)
    if not ts:
        header = thread_header(today)
        ts = client.chat_postMessage(channel=CHANNEL[1], text=header)["ts"]
        # Saved now, not after the first upload: a `text_tracker nds` row
        # (tracker_copy, another process) finds the thread through this file,
        # and a re-run never opens a second one. "texted" outlives a morning
        # whose thread would not open.
        state.update(ts=ts, posted=[])
        sp.write_text(json.dumps(state))
        log(f"[nds] opened thread {ts} in {CHANNEL[0]}")
        client.chat_postMessage(channel=CHANNEL[1], thread_ts=ts,
                                text=thread_contents(artifacts))
        from automations.shared.slack_metrics_post import pin_message
        pin_message(client, CHANNEL[1], ts, log=log)
    elif say.strip() and any(artifacts.values()):
        client.chat_postMessage(channel=CHANNEL[1], thread_ts=ts, text="*%s*" % say.strip())
    return state


#: the morning file's page off the Vantura board's 'NDS Activation by WE' tab
ACTIVATION_WEEK_PART = "activation_by_we"


def activation_week_page(today: dt.date, log=print, now: Optional[dt.datetime] = None,
                         bundle: str = "morning") -> str:
    """Carlos 2026-12-22, a phone screenshot of the 'NDS Activation by WE' tab:
    "Let's add this screenshot to the morning file right under one of the
    activation reports".

    Shot right after the morning order-log rewrite (the tab's formulas read the
    order log, so the picture has that morning's numbers) and dropped into
    today's morning PDF -- only BEFORE that PDF goes: a part dropped after it
    is texted alone to both chats, and a later `rerun nds_metrics` must never
    do that. A failed shot marks the page 'nothing today', so the PDF does not
    wait for it. `bundle` = the file it goes in (the 1pm redo: "redo")."""
    from automations.nds_metrics import activation_week_tab as AW
    from automations.text_bundles import config as TC
    from automations.text_bundles import store as ST
    now = now or dt.datetime.now()
    if today != now.date():
        log(f"[nds] activation by week page: {today} is not today -- not for the morning file")
        return "not today"
    if ST.is_sent(bundle, today):
        log(f"[nds] activation by week page: today's {bundle} file already went -- not added")
        return "already sent"
    try:
        png = AW.render_png(OUT_DIR / f"nds_activation_by_we_{today.isoformat()}.png", log=log)
    except Exception as e:  # noqa: BLE001 -- the file goes without it
        ST.mark_none(bundle, ACTIVATION_WEEK_PART, today, f"shot failed: {type(e).__name__}")
        log(f"[nds] activation by week page FAILED ({type(e).__name__}: {str(e)[:160]}) "
            f"-- the morning file goes without it")
        return "failed"
    if ST.is_sent(bundle, today):             # the PDF went while the picture was taken
        log(f"[nds] activation by week page: the {bundle} file went meanwhile -- not added")
        return "already sent"
    title = "NDS Activation by Week Ending — %s %d" % (today.strftime("%B"), today.day)   # dated like the other pages
    res = ST.drop(TC.token(bundle, ACTIVATION_WEEK_PART), title, [png], now=now)
    log(f"[nds] activation by week page -> {bundle} file ({res})")
    return "dropped"



# THE 1PM REDO (Carlos 2026-12-30: "by 1pm tableau should always have updated
# again. can you redo the morning file everyday at 1pm and resend it on the a
# players text chain"). nds_metrics_redo runs `--redo redo` from 13:00 on Lucy 2,
# right after nds_churn_redo (`nds_churn --refresh`) put a fresh export of the
# day in place: every page of the morning file this machine draws off Tableau is
# built again and dropped into that bundle (text_bundles.config "redo"), and the
# NDS Tracker is shot again and painted like Lucy 3's copy. NOTHING is posted in
# Slack and nothing is texted from here: the bundle's own ticks send the file
# (A Players, 13:30-14:00), the morning's page standing in for any that fails.
REDO_EXPORT_FRESH_MIN = 45      # nds_churn_redo pulled it this recently: read it, no second pull
REDO_TRACKER_ID = "nds"         # tableau_screenshots pages.py id
REDO_TRACKER_CHANNEL = CHANNEL[1]   # its owners' copy: Carlos + Nico yellow, the org blue


def morning_file_sections() -> Dict[str, str]:
    """{section id: morning-file part}: the sections whose text route drops them
    into the Morning Reports PDF (b2b_dispositions TEXT_ROUTES) -- the ones a
    redo builds again. office_churn only stands in on a SaraPlus morning, and
    teams_board's page is the sales board shot text_bundles takes."""
    from automations.b2b_dispositions import config as BD
    out = {}
    for sid in sorted(TEXT_SECTIONS - TEXT_WHEN_NAMED - SARA_ONLY):
        for route in BD.TEXT_ROUTES.get((TEXT_CAMPAIGN, "nds_" + sid)) or []:
            if str(route).startswith("BUNDLE:morning:"):
                out[sid] = str(route).split(":", 2)[2]
    return out


def _redo_export(today: dt.date, log=print) -> Path:
    """Today's export as nds_churn_redo just pulled it, or pulled again here."""
    day = OUT_DIR / f"nds_orderlog_{today.isoformat()}.csv"
    if day.exists():
        age = (time.time() - day.stat().st_mtime) / 60
        if age < REDO_EXPORT_FRESH_MIN:
            log(f"[nds] redo: today's export was pulled {age:.0f} min ago -- reading it")
            return pull(today, log=log)
    return refresh(today, log=log)


def redo_tracker(today: dt.date, bundle: str, log=print) -> str:
    """The NDS Tracker shot now on this machine and painted for its channel the
    way Lucy 3 paints the Country Trackers copy (highlight.py), dropped into
    `bundle`. A failed shot leaves the page to the bundle's base (the morning's)."""
    from automations.shared.tableau_patchright import tableau_session
    from automations.tableau_screenshots import capture as cap
    from automations.tableau_screenshots import highlight as HL
    from automations.tableau_screenshots import pages as P
    from automations.text_bundles import config as TC
    from automations.text_bundles import store as ST
    from automations.tracker_texts import config as TT
    spec = P.by_id(REDO_TRACKER_ID)
    out = OUT_DIR / f"redo_tracker_{today.isoformat()}"
    out.mkdir(parents=True, exist_ok=True)
    try:
        with tableau_session(allow_form_login=False, verbose=False) as page:
            png = Path(cap.capture_page(page, spec, out, verbose=False))
    except Exception as e:  # noqa: BLE001 -- the morning's tracker stands in
        log(f"[nds] redo: NDS Tracker shot FAILED ({type(e).__name__}: {str(e)[:160]}) "
            f"-- the morning's goes in the file")
        return "failed"
    painted = Path(HL.Highlighter().png_for(REDO_TRACKER_CHANNEL, png, spec))
    log("[nds] redo: NDS Tracker shot%s" % (" and highlighted" if painted != png
                                            else " (NOT highlighted)"))
    res = ST.drop(TC.token(bundle, "tracker"), TT.caption(spec, today), [painted])
    log(f"[nds] redo: tracker -> {bundle} file ({res})")
    return "dropped"


def redo_morning_file(today: dt.date, bundle: str, log=print) -> int:
    """--redo BUNDLE: the morning file's pages again off a fresh export (see
    REDO above). Exit 1 when a page could not be rebuilt (the file still goes,
    with the morning's page in its place)."""
    from automations.text_bundles import config as TC
    from automations.text_bundles import store as ST
    if not (TC.BUNDLES.get(bundle) or {}).get("base"):
        log(f"[nds] --redo {bundle}: not a redo bundle in text_bundles.config")
        return 2
    if ST.is_sent(bundle, today):
        log(f"[nds] redo: today's {bundle} file already went -- nothing to do")
        return 0
    cols, crew = load_crew(_redo_export(today, log=log))
    titles = {sid: (title, fn) for sid, _e, title, fn in SECTIONS}
    when = f"{today.strftime('%B')} {today.day}"
    failed = []
    for sid, part in morning_file_sections().items():
        title, fn = titles[sid]
        try:
            art = fn(cols, crew, today)
        except Exception as e:  # noqa: BLE001 -- one page never sinks the rest
            log(f"[nds] redo: {sid} FAILED ({type(e).__name__}: {str(e)[:160]}) "
                f"-- the morning's page goes in the file")
            failed.append(sid)
            continue
        if not art:
            log(f"[nds] redo: {sid} built nothing -- the morning's page goes in the file")
            continue
        heads = getattr(art, "headings", None)
        paths = [str(x) for x in (list(art) if isinstance(art, (list, tuple)) else [art])]
        text = ("\n".join(f"{h} — {when}" for h in heads) if heads else f"{title} — {when}")
        log(f"[nds] redo: {sid} -> {bundle} file ({ST.drop(TC.token(bundle, part), text, paths)})")
    try:
        from automations.nds_metrics import order_log_tab
        order_log_tab.refresh(today)          # the activation page reads the tab
        if activation_week_page(today, log=log, bundle=bundle) != "dropped":
            failed.append(ACTIVATION_WEEK_PART)
    except Exception as e:  # noqa: BLE001
        log(f"[nds] redo: order log tab / activation page FAILED ({type(e).__name__}: {str(e)[:160]})")
        failed.append(ACTIVATION_WEEK_PART)
    try:
        if redo_tracker(today, bundle, log=log) != "dropped":
            failed.append("tracker")
    except Exception as e:  # noqa: BLE001
        log(f"[nds] redo: tracker FAILED ({type(e).__name__}: {str(e)[:160]})")
        failed.append("tracker")
    log("[nds] redo: done" + (f" -- the morning's page stands in for: {', '.join(failed)}"
                              if failed else ""))
    return 1 if failed else 0

def post_thread(artifacts, today, log=print, force: bool = False,
                slot=(), named=(), say: str = "", texts: bool = True) -> List[str]:
    """Open (once a day) or extend today's thread. `slot` = the AT_POST_TIME
    sections this run fetches at their slot: all of them on the morning run,
    only the named ones on an --only run. `say` = one line before the boards
    in a thread that is already open (why they are there again).
    -> the sections Slack did not take ([] on a good day); a re-run posts
    just those.

    THE MORNING FILE FIRST (2026-12-20, Carlos: "There's reporting a missing in
    the morning file today"): the pages used to be handed over after the last
    board, so one Slack upload that hung at 6:23 ended the run and the 7:30 PDF
    went without its six NDS pages, all of them already built."""
    from automations.shared.slack_metrics_post import _client
    from automations.nds_metrics import sara_orderlog
    client = _client()
    sp = _state_path(today)
    state = json.loads(sp.read_text()) if sp.exists() else {}
    failed: List[str] = []
    try:
        state = _open_thread(client, artifacts, today, sp, state, say, log=log)
    except Exception as e:  # noqa: BLE001 -- Slack trouble never costs the morning file
        log(f"[nds] thread: {type(e).__name__}: {str(e)[:160]}")
    if texts:
        text_sections(artifacts, today, state, log=log, force=force, named=named)
        sp.write_text(json.dumps(state))
    else:
        log("[nds] text: --no-text, the thread only")
    ts = state.get("ts")
    if not ts:
        log("[nds] the thread did not open -- nothing posted in Slack")
        return ["the thread"]
    in_a_row = 0
    for (sid, emoji, title, _fn) in postable_sections():
        if sid in AT_POST_TIME:
            if sid in slot:
                state = _post_at_slot(sid, client, today, sp, state, log=log,
                                      force=force)
            continue
        path = artifacts.get(sid)
        if not path or (sid in state["posted"] and not force):
            continue
        paths = list(path) if isinstance(path, (list, tuple)) else [path]
        # Two boards in a row that would not go = Slack is out, not one slow
        # upload: the rest wait for the re-run instead of a minute each.
        if in_a_row >= 2 or not _upload_board(client, ts, sid, caption(sid, emoji, title), paths, log=log):
            failed.append(sid)
            in_a_row += 1
            continue
        in_a_row = 0
        # Slack shares an upload asynchronously: two sent a second apart can
        # land swapped (the Team Tree kept showing up between the activation
        # reports, Carlos 2026-11-14). A short pause keeps SECTIONS order.
        time.sleep(POST_GAP_SECONDS)
        if sid not in state["posted"]:
            state["posted"].append(sid)
        if sid in FROM_LOG and sara_orderlog.on() and sid not in state.setdefault("from_sara", []):
            state["from_sara"].append(sid)         # Tableau's copy posts again when it is back
        sp.write_text(json.dumps(state))
        log(f"[nds] posted {sid}")
    sp.write_text(json.dumps(state))
    return failed


def delete_today(today, log=print) -> None:
    """Delete today's NDS Metrics thread — the parent and every reply LUCY
    posted in it (Carlos 2026-10-23: 'delete the NDS metrics thread posted
    today and repost everything with the correct info'). Only Lucy's own
    messages; state cleared so the next --post opens a fresh thread."""
    from automations.shared.slack_metrics_post import _client
    client = _client()
    sp = _state_path(today)
    if not sp.exists():
        log("[nds] no thread state for today — nothing to delete")
        return
    ts = json.loads(sp.read_text()).get("ts")
    if ts:
        try:
            replies = client.conversations_replies(channel=CHANNEL[1],
                                                   ts=ts, limit=200)
            msgs = replies.get("messages", [])
        except Exception as e:  # noqa: BLE001
            log(f"[nds] couldn't list the thread ({e}) — deleting parent only")
            msgs = [{"ts": ts}]
        # children first, parent last
        for m in sorted(msgs, key=lambda m: m.get("ts", ""), reverse=True):
            try:
                client.chat_delete(channel=CHANNEL[1], ts=m["ts"])
            except Exception as e:  # noqa: BLE001
                if "message_not_found" not in str(e):
                    log(f"[nds] delete {m.get('ts')} failed: {str(e)[:100]}")
        log(f"[nds] deleted today's thread ({len(msgs)} message(s))")
    sp.unlink()


def reply_is_section(m: dict, sid: str, title: str) -> bool:
    """Does thread reply `m` carry section `sid`? Its caption names the
    title in bold (matched WITHOUT the emoji: Slack may hand the emoji back
    as a shortcode), or -- a files_upload_v2 reply often has EMPTY text, the
    caption lives on the file -- the upload's filename says it: an
    'nds_order_log...png', or the house workbook's 'Order Log 11-09-2026.xlsx'
    (case + spaces folded; that name never matched 'order_log', which is why
    the 2026-11-09 re-post left the morning copy in the thread)."""
    txt = (m.get("text") or "").strip()
    if f"*{title}*" in txt:
        return True
    for f in (m.get("files") or []):
        name = (f.get("name") or "").lower().replace(" ", "_")
        if sid in name:
            return True
    return False


def prune_sections(sids, today, log=print) -> None:
    """Delete ONE section's reply(ies) from today's thread and clear it
    from state, so --post can replace just that board (Carlos 2026-10-28:
    the Verizon tree landed in the NDS thread and only that message
    should go)."""
    from automations.shared.slack_metrics_post import _client
    client = _client()
    sp = _state_path(today)
    if not sp.exists():
        log("[nds] no thread state — nothing to prune")
        return
    state = json.loads(sp.read_text())
    ts = state.get("ts")
    titles = {sid: title for sid, _emoji, title, _fn in SECTIONS if sid in sids}
    if not ts or not titles:
        return
    replies = client.conversations_replies(channel=CHANNEL[1], ts=ts,
                                           limit=200).get("messages", [])
    pruned = 0
    for m in replies:
        if m.get("ts") == ts:
            continue                      # never the thread parent
        for sid, title in titles.items():
            if reply_is_section(m, sid, title):
                try:
                    client.chat_delete(channel=CHANNEL[1], ts=m["ts"])
                    pruned += 1
                    log(f"[nds] pruned {sid} reply {m['ts']}")
                except Exception as e:  # noqa: BLE001
                    log(f"[nds] prune {m['ts']} failed: {str(e)[:120]}")
                break
    if not pruned:
        log(f"[nds] prune: no reply in the thread matched {sorted(titles)}")
    state["posted"] = [x for x in state.get("posted", []) if x not in sids]
    sp.write_text(json.dumps(state))


def older_copies(replies, sids) -> list:
    """[(sid, reply)] for every reply that a LATER one in the same thread puts
    out of date: the same section's title, in bold, in the caption. By caption
    only -- 'activation_by_week' is also inside the Tableau twin's file name --
    and never the last copy of a board."""
    titles = {sid: title for sid, _emoji, title, _fn in SECTIONS if sid in sids}
    out = []
    for sid, title in titles.items():
        mine = sorted((m for m in replies if m.get("files") and f"*{title}*" in (m.get("text") or "")),
                      key=lambda m: float(m.get("ts") or 0))
        out += [(sid, m) for m in mine[:-1]]
    return sorted(out, key=lambda x: float(x[1]["ts"]))


def drop_old(sids, today, log=print, live: bool = False) -> int:
    """After a correction went up again (--force): delete today's older copies
    of those boards, keep the newest (Carlos 2026-12-17: "make sure on the nds
    thread you delete the incorrect ones"). Lists them unless `live`."""
    from automations.shared.slack_metrics_post import _client
    client = _client()
    sp = _state_path(today)
    ts = json.loads(sp.read_text()).get("ts") if sp.exists() else None
    if not ts:
        log("[nds] drop-old: no thread today")
        return 0
    replies = [m for m in client.conversations_replies(channel=CHANNEL[1], ts=ts, limit=200).get("messages", [])
               if m.get("ts") != ts]                                          # never the thread parent
    n = 0
    for sid, m in older_copies(replies, set(sids)):
        when = dt.datetime.fromtimestamp(float(m["ts"])).strftime("%H:%M:%S")
        what = f"{sid} posted {when} ({', '.join(f.get('name') or '?' for f in m['files'])})"
        if not live:
            log(f"[nds] drop-old: WOULD delete {what}")
            n += 1
            continue
        try:
            client.chat_delete(channel=CHANNEL[1], ts=m["ts"])
            log(f"[nds] drop-old: deleted {what}")
            n += 1
        except Exception as e:  # noqa: BLE001
            log(f"[nds] drop-old: {what} NOT deleted: {str(e)[:120]}")
    log(f"[nds] drop-old: {n} older cop{'y' if n == 1 else 'ies'} {'deleted' if live else 'found'}")
    return n


def dm_previews(artifacts, user, log=print) -> None:
    """`user` = one Slack id (a PREVIEW DM, the original use) or a comma-
    separated list (Carlos 2026-11-06: "send to sebastian and i on slack" --
    one group DM from Lucy with the board, no PREVIEW wording)."""
    from automations.shared import slack_metrics_post as smp
    users = [u.strip() for u in str(user).split(",") if u.strip()]
    stamp = dt.date.today().strftime("%B %d, %Y")
    for sid, emoji, title, _fn in SECTIONS:
        path = artifacts.get(sid)
        if not path:
            continue
        for pp in (path if isinstance(path, (list, tuple)) else [path]):
            if len(users) > 1:
                res = smp.dm_users_with_file(
                    Path(pp), users=users, file_name=Path(pp).name,
                    comment=caption(sid, emoji, title, f" — {stamp}"))
                log(f"[nds] sent {sid} to {len(users)} people ({res.get('mode')})")
            else:
                smp.dm_user_with_file(
                    Path(pp), user=users[0], file_name=Path(pp).name,
                    comment=caption(sid, emoji, title, " — just to you, not posted."))
                log(f"[nds] DM'd {sid}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="nds_metrics")
    ap.add_argument("--today", default=None, metavar="YYYY-MM-DD")
    ap.add_argument("--only", default=None,
                    help="comma-separated section ids")
    ap.add_argument("--dm", default=None, metavar="U...",
                    help="DM previews to this user; never touches the channel")
    ap.add_argument("--post", action="store_true",
                    help="post the live NDS Metrics thread")
    ap.add_argument("--no-post", action="store_true",
                    help="build only: cancels the --post `rerun nds_metrics` always carries, so a "
                         "new board can be looked at first (`rerun preview_tab "
                         "output/nds_metrics/<png>` brings it back to the laptop)")
    ap.add_argument("--redo", default=None, metavar="BUNDLE",
                    help="the 1pm redo: build the morning file's Tableau pages again off a fresh export and drop "
                         "them into that text bundle (redo); posts and texts NOTHING itself")
    ap.add_argument("--from-sara", action="store_true",
                    help="Tableau is down: build every board the order log feeds off yesterday's export brought up "
                         "to this morning's SaraPlus (sara_orderlog). The boards only Tableau draws are left out; "
                         "the first run after Tableau is back posts them all again")
    ap.add_argument("--sara-check", action="store_true",
                    help="READ-ONLY: that stand-in built for the last days Tableau did answer, next to Tableau's own. "
                         "Logs only")
    ap.add_argument("--delete-today", action="store_true",
                    help="delete today's NDS Metrics thread (Lucy's own "
                         "posts) and clear its state; pair with --repull "
                         "--post to repost fresh")
    ap.add_argument("--drop-old", default=None, metavar="SIDS",
                    help="delete today's OLDER copies of these boards from the thread and keep the newest, after a "
                         "corrected one went up with --force. Only lists them unless --yes")
    ap.add_argument("--yes", action="store_true", help="with --drop-old: really delete")
    ap.add_argument("--prune", default=None,
                    help="comma-separated section ids: delete just their "
                         "replies from today's thread (then usually --only "
                         "<same> --post to replace them)")
    ap.add_argument("--repull", action="store_true",
                    help="delete today's SOH + order-log caches first (test "
                         "a fresh pull, e.g. a new dealer login)")
    ap.add_argument("--force", action="store_true",
                    help="re-post sections already in today's thread state "
                         "(replace a bad one); pair with --only")
    ap.add_argument("--tracker-from", default=None, metavar="PNG",
                    help="with --only nds_tracker --force: post this picture (a path under output/) as the NDS "
                         "Tracker instead of the Country Trackers thread's copy, e.g. the morning file's page "
                         "output/text_bundles/<date>/morning/tracker__0.png")
    ap.add_argument("--no-text", action="store_true",
                    help="with --post: the thread only. A board that also goes in the morning file would "
                         "otherwise be texted by itself to both chats once that file has gone")
    ap.add_argument("--say", default="", metavar="WORDS",
                    help="with --post: one line in the open thread before the boards, e.g. why --force puts them "
                         "there again")
    ap.add_argument("--rep-check", action="store_true",
                    help="read-only: the per-rep order-log pictures vs the morning activation revenue "
                         "overview vs the last deposit (CS tab), per rep and per order; logs only")
    ap.add_argument("--rep-shot", default=None, metavar="NAME",
                    help="build ONE rep's order-log screenshot (name substring; "
                         "'all' = every rep) and DM it to --dm; nothing posted")
    ap.add_argument("--dm-reps", default=None, metavar="KEY=U...,...",
                    help="with --rep-shot: DM each rep THEIR OWN picture; KEY = the rep's name "
                         "words joined by '_' (jacob_ortega=U0ATXM9KYPM). Every KEY must match "
                         "exactly one rep or nothing is sent; reps with no KEY are skipped")
    ap.add_argument("--thread-pdf", action="store_true",
                    help="with --rep-shot: post every picture as ONE PDF into today's NDS Metrics "
                         "thread (#alphalete-gp-sales; never opens a thread). With or without --dm")
    ap.add_argument("--pdf-to", default=None, metavar="U...,U...",
                    help="with --rep-shot: send every picture as ONE PDF, as Lucy, to these Slack ids "
                         "(one = a DM, several = one group DM). Nothing in the thread, no rep DMs "
                         "unless --dm / --dm-reps are given too (Carlos 2026-12-09: 'send a file of "
                         "the reps order log ... to alphaletegp and carlos')")
    ap.add_argument("--posted-check", nargs="?", const="", default=None, metavar="NAME",
                    help="READ-ONLY: this morning's Tableau order log vs a FRESH pull (its own file) -- "
                         "how each reads the lines the pictures call 'Active (not posted)'; NAME = one "
                         "rep's lines too. Logs only")
    ap.add_argument("--orderlog-scrub", action="store_true",
                    help="READ-ONLY: what changed in SCI's NDS Order Log (columns vs the 11/15 copy, each "
                         "status column's values, spe.Status vs this morning's SaraPlus feed, our picture "
                         "status vs SCI's Tracker Status). Logs only")
    ap.add_argument("--dm-reps-dry", action="store_true",
                    help="with --rep-shot: log who would get which picture, send nothing "
                         "(covers --dm too)")
    ap.add_argument("--daily", action="store_true",
                    help="with --rep-shot: the standing 9am send (launchd com.alphalete.nds-rep-dms): "
                         "each picture to each person at most once a day (state file; a retry "
                         "sends only what failed), a bad map row is skipped, not fatal. "
                         "'--dm sheet' / '--dm-reps sheet' read who gets what off the control "
                         "sheet's 'NDS Rep Slack IDs' tab (an 'ALL PDF' row gets every picture as ONE PDF)")
    ap.add_argument("--comp-grid", action="store_true",
                    help="with --rep-shot: also send the AT&T comp grid picture (nds_churn.comp_grid) to "
                         "everyone who gets an order log, and with --thread-pdf post it in the thread too. "
                         "--daily does the DMs by itself on COMP_GRID_DAYS (Mon, Fri)")
    ap.add_argument("--tab", action="store_true",
                    help="refresh the 'NDS Order Log' tab on the Vantura board from "
                         "today's wireless feed; alone = ONLY that, no pull, no post")
    ap.add_argument("--feed-trace", default=None, metavar="TEXT",
                    help="READ-ONLY: show how --today's cached wireless feed files its line rows "
                         "under orders (mismatched line counts, numbers under two orders, and the "
                         "orders matching TEXT); nothing is pulled, written or posted")
    ap.add_argument("--tier-columns", action="store_true",
                    help="Revenue Board: tier-bonus potential columns (preview; off by default)")
    a = ap.parse_args(argv)
    if a.no_post:
        a.post = False                    # base_args carry --post; build only
    if a.tracker_from:
        from automations.nds_metrics import tracker_copy
        from automations.shared.preview_tab import checked_path
        tracker_copy.USE_FILE = checked_path(a.tracker_from)      # a picture under output/, or ValueError
    FLAGS["tier_columns"] = bool(getattr(a, "tier_columns", False)) or FLAGS["tier_columns"]
    today = (dt.date.fromisoformat(a.today) if a.today else dt.date.today())
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    if a.rep_shot and a.daily and not a.dm_reps_dry:
        # the 9:20 retry after a good 9:00: done before any pull or picture
        from automations.nds_metrics import rep_order_log as ROL
        if ROL.daily_complete(today):
            print(f"[nds] order log DMs: everything already sent today ({today}), nothing to do")
            print("=== done ===", flush=True)
            return 0

    if a.redo:
        # wins over --post: the 1pm file is built here and sent by its own bundle
        rc = redo_morning_file(today, a.redo)
        print("=== done ===", flush=True)
        return rc

    if a.sara_check:
        from automations.nds_metrics import sara_orderlog
        return sara_orderlog.check(today)

    if a.orderlog_scrub:
        # Carlos 2026-12-09: "scrub the order log, and cross-reference with
        # Sara Plus and what you've been posting" -- read-only.
        from automations.nds_metrics import orderlog_scrub
        orderlog_scrub.run(today)
        print("=== done ===", flush=True)
        return 0

    if a.posted_check is not None:
        # Carlos 2026-12-09: "are you sure tableau isn't updating?" -- read-only.
        from automations.nds_metrics import posted_check
        posted_check.run(today, name=a.posted_check or None)
        print("=== done ===", flush=True)
        return 0

    if a.feed_trace is not None:
        # wins over every other switch (rerun appends to base_args, so --post
        # is always there): a look at the cache, nothing else
        from automations.nds_metrics import wireless_pull
        rc = wireless_pull.trace(today, a.feed_trace)
        if today == dt.date.today():
            # ... and what today's refresh would do to the tab, still without writing
            from automations.nds_metrics import order_log_tab
            order_log_tab.dry_run(today)
        print("=== done ===", flush=True)
        return rc

    if a.tab and not (a.post or a.dm or a.only):
        # The tab by itself (Carlos 2026-10-29): today's cached feed -> tab.
        from automations.nds_metrics import order_log_tab
        order_log_tab.refresh(today)
        print("=== done ===", flush=True)
        return 0

    if a.delete_today:
        delete_today(today)
    if a.drop_old:
        drop_old(set(a.drop_old.split(",")), today, live=a.yes)
        print("=== done ===", flush=True)
        return 0
    if a.prune:
        prune_sections(set(a.prune.split(",")), today)
    if a.repull:
        for f in OUT_DIR.glob(f"*_{today.isoformat()}.csv"):
            f.unlink()
            print(f"[nds] --repull: dropped {f.name}")
    if a.from_sara:
        # Carlos 2026-12-15: the SaraPlus history first (it dates the activations), then the stand-in
        from automations.nds_metrics import sara_orderlog
        load_soh()
        sara_orderlog.build(today)
        sara_orderlog.os.environ[sara_orderlog.ENV] = "1"
    path = pull(today)
    cols, crew = load_crew(path)
    if a.rep_check:
        # Carlos 2026-11-20: "does this match the activation revenue report
        # that you send every morning? Cross-reference everything."
        from automations.nds_metrics import rep_order_log as ROL
        ROL.cross_check(cols, crew, today)
        print("=== done ===", flush=True)
        return 0
    if a.rep_shot:
        # Carlos 2026-11-14: the order log as a per-rep screenshot, not a
        # file. Preview path: build the named rep(s), DM them, stop.
        from automations.nds_metrics import rep_order_log as ROL
        which = a.rep_shot.strip().lower()
        reps = None if which in ("all", "active") else [a.rep_shot]
        # Carlos 11/20: "send me everything actives reps order log sheet" /
        # "send to sebastian and I" -- `active` = not Terminated on the NDS
        # Sales Board; --dm takes several Slack ids, comma-separated.
        shots = ROL.build(cols, crew, today, OUT_DIR, reps=reps, active_only=(which == "active"))
        if not shots:
            print(f"[nds] rep order log: no rep matches {a.rep_shot!r}")
            return 1
        # Carlos 11/21: "send them their own order log sheet in slack" --
        # each rep their own picture only (--dm-reps); --dm gets every one.
        # Carlos 11/23: "every morning send the reps the updated order log at
        # 9am. send sebastian and i alll of them" -- the 9am launchd job reads
        # both lists off the control sheet (`sheet`) and sends with --daily.
        everyone = [u.strip() for u in (a.dm or "").split(",") if u.strip()]
        spec = a.dm_reps
        pdf_people = []          # 'ALL PDF' rows: every picture as ONE PDF DM (Carlos 2026-12-25)
        from_sheet = [x for x in (a.dm, a.dm_reps) if str(x or "").strip().lower() == "sheet"]
        if from_sheet:
            try:
                got = ROL.sheet_slack_map(with_pdf=True)
            except Exception as e:  # noqa: BLE001
                print(f"[nds] order log DMs: can't read the '{ROL.SLACK_MAP_TAB}' tab, NOTHING sent: "
                      f"{type(e).__name__}: {e}")
                return 1
            sheet_all, sheet_spec = got[0], got[1]
            if str(a.dm or "").strip().lower() == "sheet":
                everyone = sheet_all
                pdf_people = list(got[2]) if len(got) > 2 else []
            if str(a.dm_reps or "").strip().lower() == "sheet":
                spec = sheet_spec
        rc = 0
        extra = None
        # Carlos 2026-12-06: "Every monday and friday include this comp grid
        # with the rep order log to the rep." Carlos 12/7: "send a picture of
        # the comp to alphaletegp" -- --thread-pdf --comp-grid also posts it in
        # the NDS Metrics thread (only when asked; Mon/Fri by itself = DMs only).
        dm_grid = bool(everyone or spec or pdf_people) and (a.comp_grid or (a.daily and today.weekday() in COMP_GRID_DAYS))
        thread_grid = bool(a.thread_pdf and a.comp_grid)
        if dm_grid or thread_grid:
            # Drawn fresh (today's office churn); a failed drawing never holds
            # the order logs back.
            try:
                from automations.nds_churn import comp_grid as CG
                extra = (CG.render_png(OUT_DIR / f"att_comp_grid_{today.isoformat()}.png", today=today),
                         "\U0001F4B5 *AT&T Comp Grid*")
            except Exception as e:  # noqa: BLE001
                print(f"[nds] comp grid NOT attached: {type(e).__name__}: {e}")
        if everyone or spec or pdf_people or not (a.thread_pdf or a.pdf_to):
            rc = ROL.send_shots(shots, today, everyone=everyone, spec=spec,
                                daily=a.daily, dry=a.dm_reps_dry,
                                lenient=str(a.dm_reps or "").strip().lower() == "sheet",
                                extra=extra if dm_grid else None, pdf_people=pdf_people)
        if a.thread_pdf:
            # Carlos 11/28: every picture as ONE PDF in today's NDS Metrics thread.
            try:
                if ROL.thread_pdf(shots, today, dry=a.dm_reps_dry,
                                  extra=extra if thread_grid else None) is None:
                    rc = 1
            except Exception as e:  # noqa: BLE001
                print(f"[nds] rep order log PDF FAILED: {type(e).__name__}: {e}")
                rc = 1
        if a.pdf_to:
            # Carlos 12/9: the same one file, to alphaletegp and him directly.
            try:
                if ROL.dm_pdf(shots, today, a.pdf_to.split(","), dry=a.dm_reps_dry) is None:
                    rc = 1
            except Exception as e:  # noqa: BLE001
                print(f"[nds] rep order log PDF (--pdf-to) FAILED: {type(e).__name__}: {e}")
                rc = 1
        print("=== done ===", flush=True)
        return rc
    only = set(a.only.split(",")) if a.only else None
    artifacts = {}
    for sid, _e, _t, fn in SECTIONS:
        if only and sid not in only:
            continue
        if sid in RETIRED | ON_REQUEST and not only:
            continue                      # cancelled / on request: built only when named by --only
        if sid in AT_POST_TIME and not only:
            continue                      # fetched at its slot by post_thread
        if sid in SARA_ONLY and not (a.from_sara or only):
            continue
        if a.from_sara and sid in TABLEAU_ONLY:
            print(f"[nds] {sid}: only Tableau draws it -- waiting")
            continue
        try:
            artifacts[sid] = fn(cols, crew, today)
        except Exception as e:  # noqa: BLE001 — one board never sinks the rest
            print(f"[nds] {sid} FAILED: {type(e).__name__}: {e}")
    slot = {sid for sid in AT_POST_TIME if not only or sid in only}
    print(f"[nds] built: {sorted(artifacts)}")
    for sid in sorted(artifacts):
        if source_for(sid):
            print(f"[nds] source {sid}: {source_for(sid)}")
    if a.dm and a.post:
        print("[nds] --dm overrides --post — previews only, nothing posted")
        a.post = False
    if a.dm:
        dm_previews(artifacts, a.dm)
    short = []
    if a.post:
        short = post_thread(artifacts, today, force=a.force, slot=slot, named=only or (), say=a.say,
                            texts=not a.no_text)
    if a.post or a.tab:
        # Every morning after the thread (Carlos 2026-10-29): the same lines the
        # order-log workbook carries, merged into the "NDS Order Log" tab on the
        # Vantura Master Sales Board. Its own try: a tab problem never sinks
        # the thread.
        try:
            from automations.nds_metrics import order_log_tab
            order_log_tab.refresh(today)
        except Exception as e:  # noqa: BLE001
            print(f"[nds] NDS Order Log tab FAILED (thread unaffected): "
                  f"{type(e).__name__}: {e}")
        # then the morning file's page off the live tab that rewrite feeds
        try:
            activation_week_page(today)
        except Exception as e:  # noqa: BLE001 -- never the thread or the tab
            print(f"[nds] activation by week page FAILED: {type(e).__name__}: {e}")
    if not a.dm and not a.post:
        print("[nds] dry-run — --dm for previews, --post for the thread")
    if short:
        # Exit 1 so the batch says so; the morning file already has its pages.
        print(f"[nds] NOT in the Slack thread: {', '.join(short)} -- `rerun nds_metrics` posts just those")
        print("=== done ===", flush=True)
        return 1
    print("=== done ===", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
