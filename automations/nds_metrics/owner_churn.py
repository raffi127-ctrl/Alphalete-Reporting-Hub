"""Wireless churn by owner -- ICD totals in Tableau's churn buckets.

Carlos 2026-11-23, right after the owners' activation summary ("I like this
one. Add me to it"): "And then do the same table for wireless churn. Include
airs and BYODs. Just the table that shows ICD totals 0-30 day 31 day 60 day
90 day Churn What tableau churn reports look at".

Since 2026-12-06 (Carlos: "lets make a table for non byod and make one with
non byod and byod together. if tableau doesnt count air lets just not look at
its churn", then the same evening: BYOD only on the left, the combined one in
the middle, "turn the two screenshots into one", no gray wording, the tier
breakdown on the right with our office marked): ONE picture. A row per owner
(the whole office, every rep); three column groups NON-BYOD | BYOD |
NON-BYOD + BYOD, each a column per Tableau churn bucket -- 0-30 Day =
activated 0-30 days ago, 30 Day = 31-60, 60 Day = 61-90, 90 Day = 91-120 (the
'Churn Buckets' the order log and the CHURNRATES views use) -- each cell
disconnected/activated + churn %. No Air anywhere -- none of the Tableau churn
views count it. On the right, the NDS CHURN tab's two tier charts (Non-BYOD,
BYOD) with OUR_OFFICE's 0-30 Day tier marked "◀ now".

  * NON-BYOD / BYOD = the same CHURNRATES view with its "Non-BYOD or BYOD"
    filter set to that value in the link (BYOD_FIELD) -- the page Carlos reads
    (his 11/29 screenshot). NEVER our own BYOD classifier: on 11/29 it split
    Khalil about 25 lines away from Tableau's filter. No filtered number =
    "n/a" (BYOD falls back to all phones minus Non-BYOD). A link filter
    Tableau ignores comes back identical to the unfiltered view; that is
    caught (_filter_took) and shown as n/a too.
  * NON-BYOD + BYOD = the view unfiltered, as below.

Before 12/06 it was ONE picture, phones + Air:

Counting -- PHONES (BYODs in) are Tableau's own numbers, AIR is added on:
  * phones = the ICD total on Smart Circle's NDS CHURNRATES view (ChurnALlExp,
    every NDS owner's reps, sliced to the owner) -- for Rafael (D2D, no NDS
    code) his office's WirelessLocalOffice churn view. Checked 2026-11-23
    (--tableau-check): our order-log count of the same phones matched the
    view's ACTIVATIONS in every bucket (Jairo 1383/1382, 1503/1503, 1485/1483,
    1263/1265; Carlos exact) but counted MORE DISCONNECTS the older the
    bucket (Jairo 90 Day 315 vs 199) -- the view leaves some later
    disconnects out (most likely non-pay), and the order-log export has no
    disconnect reason to copy that rule. So the view's numbers are used.
  * + Internet Air off the order log (none of the views carry Air): the NDS
    CHURN report's rule (nds_churn.compute.box_class + rep_churn) -- distinct
    lines activated (Posted / Disconnected) by posted date; churned =
    Disconnected.
  * an owner the view does not carry falls back to the order-log count for
    every line (phones + Air) and the subtitle says so.

Source: the NDS-SN ORDERLOG export (every NDS owner); an owner with no NDS
code (Rafael Hidalgo, 11280) comes off the D2D 'A.Order Log' by the same
rules. Both pulled with a 150-day ORDER-date window so a line activated up to
120 days ago (the 90 Day bucket) is on it.

    lucy rerun nds_metrics_probe --owner-churn "Carlos Hidalgo;Khalil Mansour;Colten Wright;Jairo Ruiz;Rafael Hidalgo" [--dm U046G04P5LG]
    ... [--thread-ts today [--thread-owners "Carlos Hidalgo;Khalil Mansour;Colten Wright;Jairo Ruiz"]]

Run it on LUCY 1: Lucy 2's Tableau login sees only 5 NDS owners. Nothing is
sent without --dm or --thread-ts, and --dm goes to those Slack ids only.
--thread-ts puts the table in the NDS Metrics thread ("today" finds today's
thread); --thread-owners = only those owners' rows in the thread's copy
(Carlos 2026-12-01: "also post the churn for me khlail colten jiaro as
well"), the DM keeps every owner asked for.

Asked for again later in the day (--views-only --refresh): the views are pulled
fresh, and since Lucy 1's Tableau login is on TOMORROW's date by the evening
(12/6, 12/10: Carlos 22/360 there, 28/383 on his own login), day_back() puts
the buckets back on today.
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.nds_metrics import owner_weeks as OW
from automations.nds_metrics.run import OUT_DIR

LOOKBACK_DAYS = 150
BUCKETS = (("0-30 Day", 0, 30), ("30 Day", 31, 60), ("60 Day", 61, 90), ("90 Day", 91, 120))
CLASSES = ("wireless", "byod", "air")          # the churn report's All Orders row
# A 150-day D2D crosstab never renders in Tableau (2026-11-23: the viz timed
# out at 120s, twice). Today's 60-day pull (fiber_metrics.pull, cached) plus
# these two older order-date chunks (days back, from -> to) cover the same
# window, each smaller than the 60 days that work.
D2D_CHUNKS = ((105, 61), (150, 106))
# The NDS export the same way (2026-12-31): 150 days in one request ran past what
# Tableau holds a connection open for ("socket hang up", every try from 1pm on).
# Days back, from -> to: no gap, no overlap.
NDS_CHUNKS = ((30, 0), (60, 31), (90, 61), (120, 91), (150, 121))
# A bucket is only shown when the order window reaches this far past its
# oldest activation (installs and shipments lag the sale) -- a shorter pull
# leaves it blank ("n/a"), never undercounted.
ACTIVATION_LAG_DAYS = 15
# Carlos 2026-12-06: two tables, no Air. The filter on his CHURN RATES page
# (11/29 screenshot: "Non-BYOD or BYOD" = Non-BYOD), set in the view's link.
BYOD_FIELD = "Non-BYOD or BYOD"
NONBYOD = "Non-BYOD"
BYOD = "BYOD"
# Carlos 2026-12-06 (evening): ONE picture. "to left have a table that shows byod
# churn only and then the middle make it stay the same where it shows non byod and
# byod combined. are you actually able to turn the two screenshots into one and
# make it look nice? some of the top wording [isn't] necessary. the wording in
# gray" + "also mark where our office is at like you do on the churn table".
# The table's column groups, in this order; the tier charts sit to the right.
KINDS = ("nonbyod", "byod", "phones")
KIND_LABEL = {"nonbyod": "NON-BYOD", "byod": "BYOD", "phones": "NON-BYOD + BYOD"}
FILTER_VALUE = {"nonbyod": NONBYOD, "byod": BYOD}      # the link filter per Tableau pull
THREAD_TITLE = "Owners — Wireless Churn"
# Whose live 0-30 day rate the tier charts mark "◀ now", like the NDS CHURN tab.
OUR_OFFICE = "Carlos Hidalgo"
# Rafael's D2D WirelessLocalOffice view IGNORED the link filter on 12/6 (the
# numbers came back identical to the unfiltered pull), so it is not pulled
# filtered: his Non-BYOD and BYOD cells say n/a.
D2D_FILTERED = False


def office_churn(header: Sequence[str], rows: list, today: dt.date
                 ) -> Tuple[Dict[str, Dict[str, int]], Dict[str, Dict[str, Dict[str, int]]]]:
    """-> (ICD total {bucket: {'act', 'disc'}}, per class {cls: {bucket: ...}})
    for one owner's order-log rows."""
    from automations.nds_churn import compute as NCC
    lines = NCC.records_from_rows(list(header), rows)
    rc = NCC.rep_churn(lines, today, buckets=BUCKETS)
    total = {b: {"act": 0, "disc": 0} for b, _lo, _hi in BUCKETS}
    per_cls = {}
    for cls in CLASSES:
        d = rc.get((cls, NCC.TOTAL)) or {}
        per_cls[cls] = d
        for b, _lo, _hi in BUCKETS:
            c = d.get(b) or {}
            total[b]["act"] += c.get("act", 0)
            total[b]["disc"] += c.get("disc", 0)
    return total, per_cls


class OfficeChurn:
    def __init__(self, label: str, source: str, total: dict, per_cls: dict, lines: int,
                 covered: int = LOOKBACK_DAYS):
        self.label = label
        self.source = source          # 'NDS' | 'D2D'
        self.total = total
        self.per_cls = per_cls
        self.lines = lines
        self.covered = covered        # days of order dates the export reached
        self.basis = "order log"      # 'tableau' once the view's phones are in
        self.views: Dict[str, Dict[str, Dict[str, int]]] = {}   # KINDS -> Tableau's buckets

    def phones_from_log(self) -> Dict[str, Dict[str, int]]:
        """The order log's phones, BYODs in, no Air -- only when Tableau has no
        unfiltered number for this owner."""
        out = {}
        for b, _lo, _hi in BUCKETS:
            out[b] = {k: sum(((self.per_cls.get(c) or {}).get(b) or {}).get(k, 0)
                             for c in ("wireless", "byod")) for k in ("act", "disc")}
        return out

    def counts(self, kind: str) -> Tuple[Optional[Dict[str, Dict[str, int]]], Optional[str]]:
        """-> ({bucket: {'act', 'disc'}} or None, 'tableau' | 'order log' | None).
        Non-BYOD comes off Tableau's filter or not at all."""
        if kind in self.views:
            return self.views[kind], "tableau"
        if kind == "phones":
            return self.phones_from_log(), "order log"
        return None, None


def pull_d2d_long(today: dt.date, log=print) -> Tuple[List[Path], int]:
    """-> (D2D crosstab paths, days of order dates covered): today's 60-day
    pull + the D2D_CHUNKS before it. A chunk that fails stops the walk back;
    the coverage is what did come back."""
    from automations.fiber_metrics.run import OUT_DIR as FOUT, pull as d2d_pull
    from automations.shared.tableau_patchright import download_crosstab_patchright
    from automations.uploaded import order_log as _ol
    paths, covered = [d2d_pull(today, log=log)], 60
    for back_from, back_to in D2D_CHUNKS:
        start = today - dt.timedelta(days=back_from)
        end = today - dt.timedelta(days=back_to)
        out = FOUT / ("d2d_orderlog_%s_%s.csv" % (start.isoformat(), end.isoformat()))
        try:
            if not (out.exists() and out.stat().st_size > 1000):
                url = _ol.ALLREPS_VIEW_URL_TMPL.format(start=start.isoformat(),
                                                       end=end.isoformat())
                download_crosstab_patchright(url, _ol.CROSSTAB_SHEET, out)
            paths.append(out)
            covered = back_from
            log("[owner-churn] D2D chunk %s..%s: %s bytes" % (start, end, format(out.stat().st_size, ",")))
        except Exception as e:  # noqa: BLE001 -- the shorter window still counts
            log("[owner-churn] D2D chunk %s..%s FAILED (%s: %s) -- covered %d days"
                % (start, end, type(e).__name__, str(e)[:120], covered))
            break
    return paths, covered


def pull_nds_long(today: dt.date, log=print):
    """The 150-day NDS order log pulled again now, in NDS_CHUNKS -> (Cols, rows,
    owner index). A chunk that fails its three tries raises: a missing month
    would undercount, not blank."""
    from automations.nds_metrics import run as NM
    from automations.office_metrics import nds_orderlog as NO
    stamp = dt.datetime.now().strftime("%H%M")
    paths = []
    for back_from, back_to in NDS_CHUNKS:
        paths.append(NM.pull(today, log=log, days=back_from, end=today - dt.timedelta(days=back_to),
                             out=OUT_DIR / ("nds_orderlog_%d-%dd_%s_%s.csv" % (back_from, back_to, today.isoformat(), stamp))))
    return load_merged(paths, log=lambda m: None, read=NO._read_csv)


def load_merged(paths: Sequence[Path], log=print, read=None):
    """Several crosstabs of the same view -> one (Cols, rows, owner index),
    columns lined up by header name."""
    if read is None:
        from automations.commission_sheet.sources import read_crosstab as read
    cols = data = i_owner = None
    for p in paths:
        c, d, io = OW.load_export(read(Path(p)), log=log)
        if cols is None:
            cols, data, i_owner = c, list(d), io
            continue
        if c.header == cols.header:
            data.extend(d)
            continue
        idx = [c.header.index(h) if h in c.header else None for h in cols.header]
        data.extend([[(r[i] if i is not None and i < len(r) else "") for i in idx] for r in d])
    return cols, data, i_owner


def read_offices(queries: Sequence[str], today: dt.date, log=print,
                 nds_path: Optional[Path] = None, d2d_path: Optional[Path] = None
                 ) -> Tuple[List[OfficeChurn], List[str]]:
    """-> (offices in the asked order, queries found on neither export)."""
    from automations.office_metrics import nds_orderlog as NO
    if nds_path is None:
        from automations.nds_metrics.run import pull
        nds_path = pull(today, log=log, days=LOOKBACK_DAYS)
    ncols, ndata, n_owner = OW.load_export(NO._read_csv(nds_path), log=log)
    log("[owner-churn] NDS-SN export %s: %d line(s), %d owner(s)"
        % (Path(nds_path).name, len(ndata),
           len({str(r[n_owner]).strip() for r in ndata if len(r) > n_owner})))
    found: Dict[str, OfficeChurn] = {}
    fallback = []
    for q in queries:
        rows, hit = OW.office_rows(ncols, ndata, n_owner, q)
        if len(hit) != 1 or not rows:
            if len(hit) > 1:
                log("[owner-churn] %r matches %d NDS owners (%s)"
                    % (q, len(hit), " | ".join(OW.owner_name(h) for h in hit)))
            fallback.append(q)
            continue
        total, per_cls = office_churn(ncols.header, rows, today)
        found[q] = OfficeChurn(OW._label(q, hit[0]), "NDS", total, per_cls, len(rows))
    missing = []
    if fallback:
        log("[owner-churn] not on the NDS export: %s -> the D2D order log" % ", ".join(fallback))
        d_covered = LOOKBACK_DAYS
        try:
            if d2d_path is None:
                d2d_paths, d_covered = pull_d2d_long(today, log=log)
            else:
                d2d_paths = [d2d_path]
            dcols, ddata, d_owner = load_merged(d2d_paths, log=log)
        except Exception as e:  # noqa: BLE001 -- the NDS rows still go out
            log("[owner-churn] D2D log unavailable (%s: %s)" % (type(e).__name__, str(e)[:160]))
            dcols = ddata = d_owner = None
        for q in fallback:
            if dcols is None:
                missing.append(q)
                continue
            rows, hit = OW.office_rows(dcols, ddata, d_owner, q)
            if len(hit) != 1 or not rows:
                missing.append(q)
                continue
            total, per_cls = office_churn(dcols.header, rows, today)
            found[q] = OfficeChurn(OW._label(q, hit[0]), "D2D", total, per_cls, len(rows),
                                   covered=d_covered)
    for q in missing:
        log("[owner-churn] %r: NOT FOUND -- left off" % q)
    return [found[q] for q in queries if q in found], missing


def offices_from_views(queries: Sequence[str], today: dt.date, log=print, fresh: bool = False
                       ) -> Tuple[List[OfficeChurn], List[str]]:
    """The picture's offices straight off Tableau's churn views, without the
    150-day order-log exports (several minutes each): an owner is NDS unless
    the name is Rafael's (his D2D view). For the Morning Reports PDF page
    (Carlos 2026-12-06: "lets add to the morning report you send via text"),
    which has to be ready by ~6:30. `fresh` = pulled again now, on today's
    date (day_back). -> (offices on a view, names on none)."""
    offices = [OfficeChurn(q, "D2D" if "RAFAEL" in q.upper() else "NDS", {}, {}, 0)
               for q in queries]
    apply_views(offices, tableau_views(offices, today, log=log, fresh=fresh), log=log)
    if fresh:
        day_back(offices, today, log=log)
    found = [o for o in offices if o.views.get("phones")]
    return found, [o.label for o in offices if not o.views.get("phones")]


# ------------------------------------------- a login that is a day ahead ----

def edge_lines(header: Sequence[str], rows: list, today: dt.date) -> Tuple[Dict[str, List[List[int]]], List[int]]:
    """-> ({kind: [[disconnected, activated] per bucket]}, [0-30 day activations
    today, tomorrow]). The first = the lines on each bucket's LAST day (30, 60,
    90, 120 days since they posted): still in it today, gone from it tomorrow."""
    from automations.nds_churn import compute as NCC
    edge = {k: [[0, 0] for _b in BUCKETS] for k in KINDS}
    recent, seen = [0, 0], set()
    for ln in NCC.records_from_rows(list(header), rows):
        cls, st = NCC.box_class(ln), (ln.get("status") or "").lower()
        key = (cls, NCC._line_key(ln))
        if cls not in ("wireless", "byod") or st not in NCC.ACTIVATED or not ln.get("posted") or key in seen:
            continue
        seen.add(key)
        age = (today - ln["posted"]).days
        recent[0] += 0 <= age <= 30
        recent[1] += -1 <= age <= 29
        for i, (_b, _lo, hi) in enumerate(BUCKETS):
            if age == hi:
                for kind in ("phones", "nonbyod" if cls == "wireless" else "byod"):
                    edge[kind][i][0] += st in NCC.DISCONNECTED
                    edge[kind][i][1] += 1
    return edge, recent


def one_day_back(view: Dict[str, Dict[str, int]], edge: Sequence[Sequence[int]]) -> Dict[str, Dict[str, int]]:
    """Tomorrow's buckets -> today's: each takes its own last day back and
    gives up the last day of the bucket before it."""
    out = {}
    for i, (b, _lo, _hi) in enumerate(BUCKETS):
        out[b] = {k: max(0, (view.get(b) or {}).get(k, 0) + edge[i][j] - (edge[i - 1][j] if i else 0))
                  for j, k in enumerate(("disc", "act"))}
    return out


OLDER = ("60 Day", "90 Day")


def this_mornings(offices: Sequence[OfficeChurn], today: dt.date) -> Dict[str, Dict[str, Dict[str, Dict[str, int]]]]:
    """{kind: {label: buckets}} off the view files the morning page left here, when the login was still on today's
    date. {} when one is missing. Nothing is pulled."""
    from automations.office_metrics import nds_churn as NC
    out: Dict[str, Dict[str, Dict[str, Dict[str, int]]]] = {}
    for kind, slug in (("phones", "all"), ("nonbyod", "all_nonbyod"), ("byod", "all_byod")):
        path = OUT_DIR / ("nds_churn_view_%s_%s.csv" % (slug, today.isoformat()))
        if not _fresh(path):
            return {}
        for o in offices:
            NC._SLICE_OWNER = o.label
            tot = NC._parse(path)["office_total"]
            if tot:
                out.setdefault(kind, {})[o.label] = _from_view(tot)
    return out


def day_back(offices: Sequence[OfficeChurn], today: dt.date, log=print, path: Optional[Path] = None) -> bool:
    """Is this login's Tableau already on tomorrow? Then put every NDS owner's
    buckets back on today, with the order log's own lines on each bucket's last
    day. The order log says which day the view is on: its 0-30 day activations
    today and tomorrow, next to the view's. -> True when it moved them.
    60 and 90 Day come from this morning's pull when it is here: the order log
    carries old disconnects the view leaves out (12/10: it made Jairo's 60 Day
    195/1582, Tableau's own was 181/1582), and a day adds next to nothing to
    them. 0-30 and 30 Day came out exact against a login on the right date.
    Rafael's D2D view is left as it is."""
    from automations.office_metrics import nds_orderlog as NO
    nds = [o for o in offices if o.source == "NDS" and o.views.get("phones")]
    if not nds:
        return False
    cols, data, i_owner = (OW.load_export(NO._read_csv(path), log=lambda m: None) if path
                           else pull_nds_long(today, log=log))
    got, off = {}, [0, 0]
    for o in nds:
        rows, hit = OW.office_rows(cols, data, i_owner, o.label)
        if len(hit) == 1:
            got[o.label], recent = edge_lines(cols.header, rows, today)
            view = o.views["phones"][BUCKETS[0][0]]["act"]
            off = [off[d] + abs(view - recent[d]) for d in (0, 1)]
    if not got or off[1] >= off[0]:
        log("[owner-churn] this login's Tableau is on %s: buckets left as they are (off the order log by %d line(s), %d if it "
            "were tomorrow's)" % (today.isoformat(), off[0], off[1]))
        return False
    log("[owner-churn] this login's Tableau is already on %s (0-30 day activations off the order log by %d line(s), %d for "
        "today's): buckets put back on %s" % ((today + dt.timedelta(days=1)).isoformat(), off[1], off[0], today.isoformat()))
    try:
        am = this_mornings(nds, today)
    except Exception as e:  # noqa: BLE001
        am = {}
        log("[owner-churn] this morning's view files unreadable (%s: %s)" % (type(e).__name__, str(e)[:100]))
    if not am:
        log("[owner-churn] NOTE no pull from this morning here: 60 and 90 Day disconnects can read a little high")
    for o in nds:
        for kind in KINDS if o.label in got else ():
            if o.views.get(kind):
                was = o.views[kind]
                o.views[kind] = one_day_back(was, got[o.label][kind])
                for b in OLDER:                                  # same activations = it was on today's date
                    m, now = ((am.get(kind) or {}).get(o.label) or {}).get(b), o.views[kind][b]
                    if m and abs(m["act"] - now["act"]) <= max(5, 0.01 * now["act"]):
                        o.views[kind][b] = dict(m)
                log("[owner-churn] %s %s: %s" % (o.label, KIND_LABEL[kind], "  ".join("%s %d/%d (was %d/%d)" % (
                    b, o.views[kind][b]["disc"], o.views[kind][b]["act"], was[b]["disc"], was[b]["act"]) for b, _lo, _hi in BUCKETS)))
    return True


def _band(rate: float) -> str:
    from automations.nds_metrics.run import _churn_band
    return _churn_band(rate)


def cells(total: dict, covered: int = LOOKBACK_DAYS) -> dict:
    out = {}
    for b, _lo, hi in BUCKETS:
        if hi + ACTIVATION_LAG_DAYS > covered:
            out[b] = {"rate": "n/a", "color": ""}       # the pull did not reach back far enough
            continue
        c = total.get(b) or {}
        if not c.get("act"):
            out[b] = {}
            continue
        rate = c["disc"] / c["act"]
        out[b] = {"act": str(c["act"]), "disc": str(c["disc"]),
                  "rate": "%s%%" % round(rate * 100, 1), "color": _band(rate)}
    return out


def tier_chart_html(byod: bool, now_tier: Optional[int] = None) -> str:
    """The daily NDS CHURN tab's churn-tier chart as an HTML table: Tier 4..1,
    the 0-30 Day band, and $ per port line (OOF / INFP) at the current Churn
    Notice's 90-day tier. `now_tier` gets the tab's "◀ now" marker."""
    from automations.nds_churn import comp
    from automations.vantura_churn import fill as VF
    band = {4: VF.GREEN, 3: VF.GREEN_PALE, 2: VF.AMBER, 1: VF.ROSE}
    labels = comp.BYOD_0_30_LABEL if byod else comp.NONBYOD_0_30_LABEL
    t90 = comp.notice_90(byod)
    rows = []
    for t in (4, 3, 2, 1):
        oof, infp = comp.payout("%d-%d" % (t, t90), byod)
        now = t == now_tier
        rows.append('<tr><td style="text-align:left%s">Tier %d%s</td>'
                    '<td style="background:%s">%s</td><td>$%d / $%d</td></tr>'
                    % (";font-weight:700" if now else "", t, " &#9664; now" if now else "",
                       band[t], labels[t], oof, infp))
    return ('<table><tr><th colspan="3" class="grp">Churn Tiers — Port %s<br>'
            '(paid at 90-day Tier %d)</th></tr>'
            '<tr><th class="wh">Tier</th><th class="wh">0-30 Day</th>'
            '<th class="wh">OOF / INFP $</th></tr>%s</table>'
            % ("BYOD" if byod else "Non-BYOD", t90, "".join(rows)))


def our_tier(offices: Sequence["OfficeChurn"], kind: str) -> Optional[int]:
    """OUR_OFFICE's tier on its 0-30 Day rate of `kind` ('nonbyod' on the
    Non-BYOD chart, 'byod' on the BYOD one); None = not on the table / no
    activations."""
    from automations.nds_churn import comp
    us = next((o for o in offices if o.label.strip().lower() == OUR_OFFICE.lower()), None)
    counts = us.counts(kind)[0] if us else None
    c = (counts or {}).get(BUCKETS[0][0]) or {}
    if not c.get("act"):
        return None
    return comp.tier_for(100.0 * c["disc"] / c["act"],
                         comp.BYOD_0_30 if kind == "byod" else comp.NONBYOD_0_30)


_PAGE_CSS = """
<style>
 .siderow table{margin:0}
 th.grp{background:#3E6491;color:#fff;font-weight:700;font-size:14px}
 .sep{border-left:3px solid #1f3b64 !important}
 .charts{display:flex;flex-direction:column;gap:16px}
</style>"""


def _sep(td: str) -> str:
    """The first cell of a column group gets the thick left rule."""
    if td.startswith('<td class="'):
        return td.replace('<td class="', '<td class="sep ', 1)
    return td.replace("<td", '<td class="sep"', 1)


def table_html(offices: Sequence["OfficeChurn"]) -> str:
    """One row per owner; a column group per KINDS, the four Tableau buckets
    in each. A group Tableau has no number for says n/a."""
    import html as _h
    from automations.b2b_metrics.rep_boards import _cell
    names = [b for b, _lo, _hi in BUCKETS]
    head1 = "".join('<th class="grp sep" colspan="%d">%s</th>' % (len(names), KIND_LABEL[k])
                    for k in KINDS)
    head2 = "".join('<th class="wh%s">%s</th>' % (" sep" if i == 0 else "", b)
                    for _k in KINDS for i, b in enumerate(names))
    trs = []
    for o in offices:
        tds = []
        for k in KINDS:
            counts, basis = o.counts(k)
            if counts is None:
                got = {b: {"rate": "n/a", "color": ""} for b in names}
            else:
                # Tableau buckets its own numbers; only an order-log count
                # depends on how far back our pull reached
                got = cells(counts, LOOKBACK_DAYS if basis == "tableau" else o.covered)
            for i, b in enumerate(names):
                td = _cell(got.get(b))
                tds.append(_sep(td) if i == 0 else td)
        trs.append('<tr><td class="lbl">%s</td>%s</tr>' % (_h.escape(o.label), "".join(tds)))
    return ('<table><tr><th class="wh" rowspan="2"></th>%s</tr><tr>%s</tr>%s</table>'
            % (head1, head2, "".join(trs)))


def picture_html(offices: Sequence["OfficeChurn"], today: dt.date, who: str = "OWNERS", tail: str = "",
                 charts: bool = True) -> str:
    """The whole picture: title with the date, the table, the two tier charts
    stacked on its right (Non-BYOD on top). No subtitle (Carlos 12/06).
    `charts=False` = the table alone (office_boards, for an office whose Churn
    Notice isn't known: the charts' dollars are the notice's)."""
    from automations.b2b_metrics.rep_boards import _CSS
    charts = ('<div class="charts">%s%s</div>'
              % (tier_chart_html(False, our_tier(offices, "nonbyod")),
                 tier_chart_html(True, our_tier(offices, "byod")))) if charts else ""
    title = "WIRELESS CHURN — %s — %s %d, %d%s" % (who, today.strftime("%B").upper(), today.day,
                                                    today.year, tail)
    return ("<html><head><meta charset='utf-8'>%s%s</head><body>"
            '<div class="board"><div class="title">%s</div>'
            '<div class="siderow" style="display:flex;gap:36px;align-items:flex-start;'
            'justify-content:center;margin-top:14px">%s%s</div></div></body></html>'
            % (_CSS, _PAGE_CSS, title, table_html(offices), charts))


def picture_png(offices: Sequence["OfficeChurn"], today: dt.date, out_dir: Path = OUT_DIR,
                file_name: str = "owner_churn.png") -> Path:
    from automations.b2b_metrics.rep_boards import _capture_board
    return _capture_board(picture_html(offices, today), out_dir / file_name, width=2000)


def office_picture(header: Sequence[str], rows: list, today: dt.date, out: Path, log=print) -> Path:
    """OUR_OFFICE's row of the table off the day's order log instead of Tableau's churn views, for a day Tableau is
    down (Carlos 2026-12-15, on the SaraPlus morning: "I also don't see the churn table on here. That one should be
    easy to make from [SaraPlus]"). `rows` = every line on his owner. Counted like the NDS CHURN tab's box, so the
    0-30 Day cells are that report's Non-BYOD and BYODs rows; a bucket with no activations stays blank (the office's
    first NDS sale was 10/19)."""
    from automations.b2b_metrics.rep_boards import _capture_board
    total, per_cls = office_churn(header, rows, today)
    o = OfficeChurn(OUR_OFFICE, "NDS", total, per_cls, len(rows))
    o.views = {"nonbyod": {b: {k: (per_cls["wireless"].get(b) or {}).get(k, 0) for k in ("act", "disc")} for b, _lo, _hi in BUCKETS},
               "byod": {b: {k: (per_cls["byod"].get(b) or {}).get(k, 0) for k in ("act", "disc")} for b, _lo, _hi in BUCKETS},
               "phones": o.phones_from_log()}
    for kind in KINDS:
        log("[owner-churn] %s %s off the order log: %s" % (o.label, KIND_LABEL[kind], "  ".join(
            "%s %d/%d" % (b, o.views[kind][b]["disc"], o.views[kind][b]["act"]) for b, _lo, _hi in BUCKETS)))
    return _capture_board(picture_html([o], today, who="OUR OFFICE", tail=" (SARAPLUS)"), out, width=2000)


def log_office(o: OfficeChurn, log=print) -> None:
    def fmt(d):
        return "  ".join("%s %d/%d" % (b, (d.get(b) or {}).get("disc", 0),
                                       (d.get(b) or {}).get("act", 0))
                         for b, _lo, _hi in BUCKETS)
    log("[owner-churn] %s (%s, %d line(s), %d days of orders): TOTAL %s"
        % (o.label, o.source, o.lines, o.covered, fmt(o.total)))
    for cls in CLASSES:
        log("[owner-churn]    %-8s %s" % (cls, fmt(o.per_cls.get(cls) or {})))


PERIOD_OF = dict(zip((b for b, _lo, _hi in BUCKETS), ("0-30", "30", "60", "90")))


def _from_view(tot: dict) -> Dict[str, Dict[str, int]]:
    return {b: {"act": int(round((tot.get(pk) or {}).get("denom") or 0)),
                "disc": int(round((tot.get(pk) or {}).get("num") or 0))}
            for b, pk in PERIOD_OF.items()}


def filtered_url(base: str, field: str = BYOD_FIELD, value: str = NONBYOD) -> str:
    """The view's link with one filter set: <view>?<field>=<value>&:iid=1 (the
    nds_activation_rate.pull form)."""
    from urllib.parse import quote
    return "%s?%s=%s&:iid=1" % (base.split("?", 1)[0], quote(field), quote(value))


def _download(url: str, sheet: str, out: Path) -> Path:
    from automations.shared.tableau_patchright import download_crosstab_patchright
    out.parent.mkdir(parents=True, exist_ok=True)
    return download_crosstab_patchright(url, sheet, out, verbose=False)


def _fresh(path: Path) -> bool:
    return path.exists() and path.stat().st_size > 200


# The three NDS pulls are only comparable when taken together. 2026-12-06: a 9am
# unfiltered file reused next to 5pm Non-BYOD / BYOD pulls (Tableau refreshed in
# between) made Non-BYOD + BYOD miss the combined number by +6/16 in one bucket
# and -6/16 in the next, and made Atef's BYOD look bigger than his total.
PULL_SPREAD_S = 30 * 60


def _pulled_together(paths: Sequence[Path]) -> bool:
    """Every file is there and they were pulled within PULL_SPREAD_S."""
    if not all(_fresh(p) for p in paths):
        return False
    times = [p.stat().st_mtime for p in paths]
    return max(times) - min(times) <= PULL_SPREAD_S


def tableau_views(offices: Sequence[OfficeChurn], today: dt.date, log=print, fresh: bool = False
                  ) -> Dict[str, Dict[str, Dict[str, Dict[str, int]]]]:
    """{'phones' | 'nonbyod' | 'byod': {label: {bucket: {'act', 'disc'}}}}: the
    ICD total phones off Tableau's own churn views -- unfiltered (BYODs in, no
    Air) and with the "Non-BYOD or BYOD" filter set to each value. NDS owners:
    Smart Circle's CHURNRATES ChurnALlExp sliced to the owner. Rafael (D2D):
    his office's WirelessLocalOffice view (locked to RAFAEL HIDALGO),
    unfiltered only (D2D_FILTERED). Missing = no view. `fresh` = pull again
    into files of their own, this morning's stay as they are."""
    day = today.isoformat() + (dt.datetime.now().strftime("_%H%M") if fresh else "")
    out: Dict[str, Dict[str, Dict[str, Dict[str, int]]]] = {k: {} for k in KINDS}
    nds = [o for o in offices if o.source == "NDS"]
    if nds:
        from automations.office_metrics import nds_churn as NC
        pulls = [(kind, url, OUT_DIR / ("nds_churn_view_%s_%s.csv" % (slug, day)))
                 for kind, url, slug in (
                     ("phones", NC.CHURN_VIEW_URL, "all"),
                     ("nonbyod", filtered_url(NC.CHURN_VIEW_URL, value=NONBYOD), "all_nonbyod"),
                     ("byod", filtered_url(NC.CHURN_VIEW_URL, value=BYOD), "all_byod"))]
        again = not _pulled_together([path for _k, _u, path in pulls])
        if again:
            log("[owner-churn] pulling the three NDS churn views together")
        for kind, url, path in pulls:
            try:
                if again:
                    _download(url, NC.WORKSHEET, path)
                for o in nds:
                    NC._SLICE_OWNER = o.label
                    tot = NC._parse(path)["office_total"]
                    if tot:
                        out[kind][o.label] = _from_view(tot)
                    else:
                        log("[owner-churn] %s: no rows on the NDS churn view (%s)" % (o.label, kind))
            except Exception as e:  # noqa: BLE001 -- that group says n/a / falls back
                log("[owner-churn] NDS churn view (%s) unavailable (%s: %s)"
                    % (kind, type(e).__name__, str(e)[:120]))
    for o in offices:
        if o.source != "D2D":
            continue
        if "RAFAEL" not in o.label.upper():
            log("[owner-churn] %s: no D2D churn view of his own -- order log" % o.label)
            continue
        from automations.wireless_churn import pull as WL
        kinds = (("phones", "rafael"), ("nonbyod", "rafael_nonbyod"), ("byod", "rafael_byod"))
        for kind, slug in kinds if D2D_FILTERED else kinds[:1]:
            try:
                path = OUT_DIR / ("wireless_churn_%s_%s.csv" % (slug, day))
                if not _fresh(path):
                    if kind == "phones":
                        path.parent.mkdir(parents=True, exist_ok=True)
                        WL.fetch_crosstab(path)
                    else:
                        _download(filtered_url(WL.VIEW_URL, value=FILTER_VALUE[kind]), WL.WORKSHEET, path)
                tot = WL.parse(path)["office_total"]
                if tot:
                    out[kind][o.label] = _from_view(tot)
                else:
                    log("[owner-churn] %s: the D2D wireless churn view (%s) came back empty"
                        % (o.label, kind))
            except Exception as e:  # noqa: BLE001
                log("[owner-churn] D2D wireless churn view (%s) unavailable (%s: %s)"
                    % (kind, type(e).__name__, str(e)[:120]))
    return out


def _filter_took(all_b: Dict[str, Dict[str, int]], non_b: Dict[str, Dict[str, int]]) -> bool:
    """Did the Non-BYOD filter really apply? An office with BYODs shows fewer
    activations through it. Identical numbers in every bucket = Tableau ignored
    the link's filter (an unknown field is dropped silently); more Non-BYOD than
    all phones cannot be either."""
    same = True
    for b, _lo, _hi in BUCKETS:
        a, n = all_b.get(b) or {}, non_b.get(b) or {}
        if n.get("act", 0) > a.get("act", 0) or n.get("disc", 0) > a.get("disc", 0):
            return False
        if (n.get("act", 0), n.get("disc", 0)) != (a.get("act", 0), a.get("disc", 0)):
            same = False
    return not same


def apply_views(offices: Sequence[OfficeChurn], views: dict, log=print) -> None:
    """Tableau's numbers onto each office, per column group. A filtered number
    that shows the filter did not take is dropped (n/a). BYOD missing but
    Non-BYOD there = all phones minus Non-BYOD (both Tableau's own numbers)."""
    for o in offices:
        phones = (views.get("phones") or {}).get(o.label)
        if phones:
            o.views["phones"] = phones
            o.basis = "tableau"
        for kind in ("nonbyod", "byod"):
            got = (views.get(kind) or {}).get(o.label)
            if got and phones and not _filter_took(phones, got):
                log("[owner-churn] %s: the %s view came back the same as the unfiltered one (or "
                    "bigger) -- the filter did not take, left n/a: %s" % (o.label, KIND_LABEL[kind], "  ".join(
                        "%s %d/%d" % (b, (got.get(b) or {}).get("disc", 0), (got.get(b) or {}).get("act", 0))
                        for b, _lo, _hi in BUCKETS)))
                got = None
            if got:
                o.views[kind] = got
        if "byod" not in o.views and phones and "nonbyod" in o.views:
            non = o.views["nonbyod"]
            o.views["byod"] = {b: {k: max(0, (phones.get(b) or {}).get(k, 0)
                                          - (non.get(b) or {}).get(k, 0)) for k in ("act", "disc")}
                               for b, _lo, _hi in BUCKETS}
            log("[owner-churn] %s BYOD = all phones minus Non-BYOD (no BYOD view)" % o.label)
        elif "byod" in o.views and "nonbyod" in o.views and phones:
            off = [b for b, _lo, _hi in BUCKETS
                   if any(o.views["nonbyod"].get(b, {}).get(k, 0) + o.views["byod"].get(b, {}).get(k, 0)
                          != phones.get(b, {}).get(k, 0) for k in ("act", "disc"))]
            if off:
                log("[owner-churn] %s: Non-BYOD + BYOD != all phones in %s (Tableau has lines in "
                    "neither filter value: %s)" % (o.label, ", ".join(off), "  ".join(
                        "%s %d/%d" % (b, phones[b]["disc"] - o.views["nonbyod"][b]["disc"] - o.views["byod"][b]["disc"],
                                      phones[b]["act"] - o.views["nonbyod"][b]["act"] - o.views["byod"][b]["act"])
                        for b in off)))
        for kind in KINDS:
            got = o.views.get(kind)
            log("[owner-churn] %s %s: %s" % (o.label, KIND_LABEL[kind], "  ".join(
                "%s %d/%d" % (b, got[b]["disc"], got[b]["act"]) for b, _lo, _hi in BUCKETS)
                if got else "not on Tableau"))


def tableau_check(offices: Sequence[OfficeChurn], today: dt.date, log=print) -> None:
    """Log Smart Circle's own CHURNRATES office totals (ChurnALlExp, every NDS
    owner's reps; port phone lines, no Air) next to ours without Air -- the
    proof the buckets line up with what the Tableau churn reports show."""
    from automations.office_metrics import nds_churn as NC
    path = OUT_DIR / ("nds_churn_view_all_%s.csv" % today.isoformat())
    try:
        if not (path.exists() and path.stat().st_size > 200):
            path.parent.mkdir(parents=True, exist_ok=True)
            NC._fetch(path, verbose=False)
    except Exception as e:  # noqa: BLE001 -- a check, never the board
        log("[owner-churn] tableau check: view unavailable (%s: %s)" % (type(e).__name__, str(e)[:120]))
        return
    periods = dict(zip((b for b, _lo, _hi in BUCKETS), ("0-30", "30", "60", "90")))
    for o in offices:
        if o.source != "NDS":
            continue
        NC._SLICE_OWNER = o.label
        try:
            tot = NC._parse(path)["office_total"]
        except Exception as e:  # noqa: BLE001
            log("[owner-churn] tableau check %s: %s" % (o.label, e))
            continue
        theirs = "  ".join("%s %d/%d" % (b, int((tot.get(pk) or {}).get("num") or 0),
                                         int((tot.get(pk) or {}).get("denom") or 0))
                           for b, pk in periods.items())
        ours = "  ".join("%s %d/%d" % (b, sum(((o.per_cls.get(c) or {}).get(b) or {}).get("disc", 0)
                                              for c in ("wireless", "byod")),
                                       sum(((o.per_cls.get(c) or {}).get(b) or {}).get("act", 0)
                                           for c in ("wireless", "byod")))
                         for b in periods)
        log("[owner-churn] tableau check %s: TABLEAU (ports) %s | OURS (phones, no Air) %s"
            % (o.label, theirs or "no rows on the view", ours))


def run(queries: Sequence[str], dm: Optional[str] = None, log=print,
        today: Optional[dt.date] = None, check: bool = False,
        thread_ts: Optional[str] = None, thread_owners: Optional[Sequence[str]] = None,
        force: bool = False, views_only: bool = False, bundle: Optional[str] = None,
        bundle_dry: bool = False, refresh: bool = False) -> int:
    """`thread_ts` (a ts or "today") = the picture also goes in the NDS
    Metrics thread, after the DM; `thread_owners` = only those owners on the
    thread's copy (the DM keeps everyone). `views_only` = Tableau's churn
    views only, no order-log exports (offices_from_views); with `refresh` they
    are pulled again and put on today's date (day_back). `bundle` = drop the
    picture into that text bundle as its BUNDLE_PART page (the Morning
    Reports PDF); a failure tells the bundle there is no page today rather
    than holding the PDF to its last tick."""
    today = today or dt.date.today()
    try:
        if views_only:
            offices, missing = offices_from_views(queries, today, log=log, fresh=refresh)
        else:
            offices, missing = read_offices(queries, today, log=log)
            for o in offices:
                log_office(o, log=log)
            if check:
                tableau_check(offices, today, log=log)
            if offices:
                apply_views(offices, tableau_views(offices, today, log=log), log=log)
        if not offices:
            log("[owner-churn] nobody found -- nothing built")
            if bundle:
                no_page_anywhere(bundle, today, "nobody on Tableau's churn views", log)
            return 1
        if bundle and _this_machine() != BUNDLE_HOME:
            # the bundle's folders are on Lucy 2: hand it the NUMBERS, it draws
            # the page (recruiting_day_texts' --deliver pattern)
            hand_off(bundle, offices, today, log, dry=bundle_dry)
            if not (dm or thread_ts):
                return 0
            bundle = None
        path = picture_png(offices, today)
    except Exception as e:  # noqa: BLE001 -- the PDF must not wait on a page that never comes
        if bundle:
            no_page_anywhere(bundle, today, "%s: %s" % (type(e).__name__, str(e)[:120]), log)
        raise
    log("[owner-churn] built %s" % path)
    if bundle and bundle_dry:
        log("[owner-churn] DRY: the %s page was drawn, not dropped" % bundle)
    elif bundle:
        drop_page(bundle, path, log)
    if dm:
        dm_table(path, offices, missing, dm, today, log=log)
    elif not thread_ts:
        log("[owner-churn] no --dm: built only, nothing sent")
    if thread_ts:
        thread_path = path
        if thread_owners:
            some = OW.pick(offices, thread_owners)
            if not some:
                log("[owner-churn] --thread-owners %s matched nobody -- nothing for the thread"
                    % "; ".join(thread_owners))
                return 0
            if len(some) < len(offices):
                thread_path = picture_png(some, today, file_name="owner_churn_thread.png")
                log("[owner-churn] thread copy: %s -> %s"
                    % (", ".join(o.label for o in some), thread_path))
        OW.post_to_todays_thread(thread_path, "\U0001F43A *%s*\nSource: Tableau" % THREAD_TITLE,
                                 thread_ts, today, title=THREAD_TITLE, force=force, log=log)
    return 0


BUNDLE_PART = "owner_churn"        # text_bundles.config morning part
BUNDLE_HOME = "Lucy 2"             # text_bundles keeps today's bundle folders there
DELIVER_FLAG = "--owner-churn-deliver"


def _this_machine() -> str:
    try:
        from automations.gap_alerts import config as gc
        return gc.this_machine()
    except Exception:  # noqa: BLE001
        return ""


def encode(p: dict) -> str:
    """Queue-safe text (no spaces / quotes): the recruiting_day_texts form."""
    import base64
    import json
    import zlib
    raw = zlib.compress(json.dumps(p, ensure_ascii=True).encode("utf-8"), 9)
    return "b64:" + base64.urlsafe_b64encode(raw).decode("ascii")


def decode(s: str) -> dict:
    import base64
    import json
    import zlib
    if not s.startswith("b64:"):
        raise ValueError("not an owner churn payload")
    return json.loads(zlib.decompress(base64.urlsafe_b64decode(s[4:].encode("ascii"))))


def to_payload(offices: Sequence[OfficeChurn], today: dt.date) -> dict:
    """Just what the picture needs: labels, sources and Tableau's numbers."""
    return {"day": today.isoformat(),
            "offices": [{"label": o.label, "source": o.source,
                         "views": {k: {b: [c.get("disc", 0), c.get("act", 0)] for b, c in v.items()}
                                   for k, v in o.views.items()}} for o in offices]}


def from_payload(p: dict) -> Tuple[List[OfficeChurn], dt.date]:
    offices = []
    for d in p.get("offices") or []:
        o = OfficeChurn(d["label"], d.get("source", "NDS"), {}, {}, 0)
        o.views = {k: {b: {"disc": int(x[0]), "act": int(x[1])} for b, x in v.items()}
                   for k, v in (d.get("views") or {}).items()}
        if o.views.get("phones"):
            o.basis = "tableau"
        offices.append(o)
    return offices, dt.date.fromisoformat(p["day"])


def _enqueue_deliver(payload: dict, log=print) -> None:
    from automations.day_orchestrator import mini_control as mc
    mc.enqueue("rerun", "nds_metrics_probe %s %s" % (DELIVER_FLAG, encode(payload)),
               by="owner_churn", machine=BUNDLE_HOME, auto=True)
    log("[owner-churn] handed the %s page to %s" % (payload.get("bundle"), BUNDLE_HOME))


def hand_off(bundle: str, offices: Sequence[OfficeChurn], today: dt.date, log=print,
             dry: bool = False) -> None:
    payload = dict(to_payload(offices, today), bundle=bundle)
    if dry:
        payload["dry"] = True
    _enqueue_deliver(payload, log)


def no_page_anywhere(bundle: str, today: dt.date, why: str, log=print) -> None:
    """Tell the bundle there is no page today, on whichever machine keeps it."""
    if _this_machine() == BUNDLE_HOME:
        _no_page(bundle, today, why, log)
        return
    try:
        _enqueue_deliver({"bundle": bundle, "day": today.isoformat(), "none": why}, log)
    except Exception as e:  # noqa: BLE001
        log("[owner-churn] could not tell %s there is no page (%s)" % (BUNDLE_HOME, e))


def drop_page(bundle: str, path: Path, log=print) -> None:
    from automations.text_bundles import config as BC
    from automations.text_bundles import store as BS
    res = BS.drop(BC.token(bundle, BUNDLE_PART), THREAD_TITLE, [path])
    log("[owner-churn] dropped into the %s bundle: %s" % (bundle, res))


def deliver(payload: dict, log=print) -> int:
    """On Lucy 2: draw the page from the handed-over numbers and drop it into
    the bundle; a 'none' payload (or a failed draw) marks the page empty."""
    bundle = payload.get("bundle") or "morning"
    day = dt.date.fromisoformat(payload["day"])
    if payload.get("none"):
        _no_page(bundle, day, payload["none"], log)
        return 0
    offices, day = from_payload(payload)
    if not offices:
        _no_page(bundle, day, "no offices in the payload", log)
        return 1
    try:
        path = picture_png(offices, day)
    except Exception as e:  # noqa: BLE001
        if not payload.get("dry"):
            _no_page(bundle, day, "%s: %s" % (type(e).__name__, str(e)[:120]), log)
        raise
    if payload.get("dry"):
        log("[owner-churn] DRY: drew %s for the %s bundle, not dropped" % (path, bundle))
        return 0
    drop_page(bundle, path, log)
    return 0


def deliver_entry(args: Sequence[str]) -> int:
    """probe.py's --owner-churn-deliver <payload>."""
    args = list(args)
    return deliver(decode(args[args.index(DELIVER_FLAG) + 1]), log=lambda m: print(m, flush=True))


def _no_page(bundle: str, today: dt.date, why: str, log=print) -> None:
    try:
        from automations.text_bundles import store as BS
        BS.mark_none(bundle, BUNDLE_PART, today, why)
        log("[owner-churn] told the %s bundle there is no page today (%s)" % (bundle, why))
    except Exception as e:  # noqa: BLE001
        log("[owner-churn] could not mark the %s page empty (%s)" % (bundle, e))


def dm_table(path: Path, offices: Sequence[OfficeChurn], missing: Sequence[str], dm: str,
             today: dt.date, log=print) -> None:
    """The picture to the Slack ids in `dm` (Carlos)."""
    import os
    from automations.shared import slack_metrics_post as smp
    as_bot = bool(os.environ.get("SLACK_BOT_TOKEN")) or smp.BOT_TOKEN_PATH.exists()
    if not as_bot:
        log("[owner-churn] no Lucy bot token on this machine -- DM from the metrics token")
    comment = ("\U0001F43A *Wireless Churn — %s* — %s\nSource: Tableau"
               % (", ".join(o.label.split()[0] for o in offices), today.strftime("%B %d, %Y")))
    if missing:
        comment += "\n(not found on Tableau: %s)" % ", ".join(missing)
    for user in [u.strip() for u in str(dm).split(",") if u.strip()]:
        smp.dm_user_with_file(path, user=user, file_name=Path(path).name, comment=comment,
                              as_bot=as_bot)
        log("[owner-churn] DM'd the churn picture to %s" % user)


def churn_diag(queries: Sequence[str], today: dt.date, log=print) -> int:
    """READ-ONLY (2026-12-06, Carlos: "dig into it now"): why two Lucys read
    different churn buckets off the same view minutes apart. Prints, for this
    machine: the NDS extract's own refresh stamp ('zzz Last Refresh (5)'), the
    unfiltered ChurnALlExp buckets pulled fresh WITH and WITHOUT :refresh=yes
    (Tableau's cache), and -- off today's cached order-log export, when this
    machine has one -- each owner's activated phone lines by posted-date age
    around the 30-day line. Sends nothing."""
    from automations.office_metrics import nds_churn as NC
    from automations.nds_metrics.run import OUT_DIR as NOUT
    from automations.tableau_screenshots import freshness as FR
    me = _this_machine() or "?"
    stamp = dt.datetime.now().strftime("%H%M%S")
    log("[churn-diag] %s at %s" % (me, dt.datetime.now().isoformat(timespec="seconds")))
    try:
        conf = FR.EXTRACTS["tableau:tracker_nds"]["stable_total"]
        rp = OUT_DIR / ("churn_diag_refresh_%s.csv" % stamp)
        _download(conf["view_url"], "zzz Last Refresh (5)", rp)
        for r in NC._decode(rp)[:6]:
            line = " | ".join(c for c in r if c.strip())
            if line:
                log("[churn-diag] %s refresh sheet: %s" % (me, line[:200]))
    except Exception as e:  # noqa: BLE001
        log("[churn-diag] %s refresh sheet unreadable (%s: %s)" % (me, type(e).__name__, str(e)[:120]))
    base = NC.CHURN_VIEW_URL.split("?", 1)[0]
    for tag, url in (("cache", base + "?:iid=1"), ("refresh=yes", base + "?:iid=1&:refresh=yes")):
        path = OUT_DIR / ("churn_diag_%s_%s.csv" % (tag.replace("=", "_"), stamp))
        try:
            _download(url, NC.WORKSHEET, path)
        except Exception as e:  # noqa: BLE001
            log("[churn-diag] %s %s pull failed (%s: %s)" % (me, tag, type(e).__name__, str(e)[:120]))
            continue
        for q in queries:
            NC._SLICE_OWNER = q
            tot = NC._parse(path)["office_total"]
            got = _from_view(tot) if tot else None
            log("[churn-diag] %s %-10s %s: %s" % (me, tag, q, "  ".join(
                "%s %d/%d" % (b, got[b]["disc"], got[b]["act"]) for b, _lo, _hi in BUCKETS)
                if got else "no rows"))
    ol = NOUT / ("nds_orderlog_150d_%s.csv" % today.isoformat())
    if not ol.exists():
        log("[churn-diag] %s has no order-log export for today -- no line ages" % me)
        return 0
    from automations.nds_churn import compute as NCC
    from automations.office_metrics import nds_orderlog as NO
    cols, data, i_owner = OW.load_export(NO._read_csv(ol), log=lambda m: None)
    for q in queries:
        rows, hit = OW.office_rows(cols, data, i_owner, q)
        if len(hit) != 1:
            continue
        ages: Dict[int, List[int]] = {}
        seen = set()
        for ln in NCC.records_from_rows(list(cols.header), rows):
            cls = NCC.box_class(ln)
            st = (ln.get("status") or "").lower()
            if cls not in ("wireless", "byod") or st not in NCC.ACTIVATED or not ln.get("posted"):
                continue
            key = (cls, NCC._line_key(ln))
            if key in seen:
                continue
            seen.add(key)
            age = (today - ln["posted"]).days
            if 26 <= age <= 35:
                a = ages.setdefault(age, [0, 0])
                a[0] += 1
                a[1] += 1 if st in NCC.DISCONNECTED else 0
        log("[churn-diag] %s order log %s: activated phones by days since posted (as of %s): %s"
            % (me, q, today.isoformat(), "  ".join(
                "%dd(%s) %d/%d" % (age, (today - dt.timedelta(days=age)).strftime("%m/%d"),
                                   ages[age][1], ages[age][0]) for age in sorted(ages))))
    return 0


def entry(args: Sequence[str]) -> int:
    """probe.py's --owner-churn "A;B;C" [--dm U...]."""
    args = list(args)
    i = args.index("--owner-churn")
    words = []
    for a in args[i + 1:]:
        if a.startswith("--"):
            break
        words.append(a.strip("'\""))
    queries = [q.strip() for q in re.split(r"[;,]", " ".join(words)) if q.strip()]
    if not queries:
        print("[owner-churn] usage: --owner-churn \"Carlos Hidalgo;Khalil Mansour\" [--dm U...]")
        return 2
    if "--churn-diag" in args:
        return churn_diag(queries, dt.date.today(), log=lambda m: print(m, flush=True))
    dm = None
    if "--dm" in args:
        j = args.index("--dm")
        dm = args[j + 1] if j + 1 < len(args) else None
    return run(queries, dm=dm, log=lambda m: print(m, flush=True),
               check="--tableau-check" in args,
               thread_ts=OW._arg(args, "--thread-ts"),
               thread_owners=OW.names_after(args, "--thread-owners") or None,
               force="--force" in args, views_only="--views-only" in args,
               bundle=OW._arg(args, "--bundle"), bundle_dry="--bundle-dry" in args, refresh="--refresh" in args)
