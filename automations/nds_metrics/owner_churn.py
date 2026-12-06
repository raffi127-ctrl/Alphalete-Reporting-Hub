"""Wireless churn by owner -- ICD totals in Tableau's churn buckets.

Carlos 2026-11-23, right after the owners' activation summary ("I like this
one. Add me to it"): "And then do the same table for wireless churn. Include
airs and BYODs. Just the table that shows ICD totals 0-30 day 31 day 60 day
90 day Churn What tableau churn reports look at".

TWO pictures since 2026-12-06 (Carlos: "lets make a table for non byod and
make one with non byod and byod together. if tableau doesnt count air lets
just not look at its churn"): NON-BYOD, then NON-BYOD + BYOD. No Air in
either -- none of the Tableau churn views count it. Each: a row per owner (the
whole office, every rep), a column per Tableau churn bucket -- 0-30 Day =
activated 0-30 days ago, 30 Day = 31-60, 60 Day = 61-90, 90 Day = 91-120 (the
'Churn Buckets' the order log and the CHURNRATES views use) -- each cell
disconnected/activated + churn %.

  * NON-BYOD = the same CHURNRATES view with its "Non-BYOD or BYOD" filter set
    to Non-BYOD in the link (BYOD_FIELD) -- the page Carlos reads (his 11/29
    screenshot). NEVER our own BYOD classifier: on 11/29 it split Khalil about
    25 lines away from Tableau's filter. No filtered number = "n/a". A link
    filter Tableau ignores comes back identical to the unfiltered view; that
    is caught (_filter_took) and shown as n/a too, never as Non-BYOD.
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
# A bucket is only shown when the order window reaches this far past its
# oldest activation (installs and shipments lag the sale) -- a shorter pull
# leaves it blank ("n/a"), never undercounted.
ACTIVATION_LAG_DAYS = 15
# Carlos 2026-12-06: two tables, no Air. The filter on his CHURN RATES page
# (11/29 screenshot: "Non-BYOD or BYOD" = Non-BYOD), set in the view's link.
BYOD_FIELD = "Non-BYOD or BYOD"
NONBYOD = "Non-BYOD"
KINDS = ("nonbyod", "phones")      # posting order: Non-BYOD first
KIND_LABEL = {"nonbyod": "NON-BYOD", "phones": "NON-BYOD + BYOD"}
THREAD_TITLES = {"nonbyod": "Owners — Wireless Churn (Non-BYOD)",
                 "phones": "Owners — Wireless Churn (Non-BYOD + BYOD)"}
# Carlos 2026-12-06: "to right of this board can you include a break down of how
# the churn tiers work. on the non byod show the non byod churn targets and on the
# combined one show the BYOD churn targets (essentially what we have on the churn
# table that gets sent out daily)" -- the NDS CHURN tab's tier charts
# (nds_churn.sheet, comp.py: Tier | 0-30 Day band | OOF / INFP $ at the Churn
# Notice's 90-day tier), same colours.
TIER_CHART_BYOD = {"nonbyod": False, "phones": True}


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


def load_merged(paths: Sequence[Path], log=print):
    """Several crosstabs of the same view -> one (Cols, rows, owner index),
    columns lined up by header name."""
    from automations.commission_sheet.sources import read_crosstab
    cols = data = i_owner = None
    for p in paths:
        c, d, io = OW.load_export(read_crosstab(Path(p)), log=log)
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


def tier_chart_html(byod: bool) -> str:
    """The daily NDS CHURN tab's churn-tier chart as an HTML table: Tier 4..1,
    the 0-30 Day band, and $ per port line (OOF / INFP) at the current Churn
    Notice's 90-day tier."""
    from automations.nds_churn import comp
    from automations.vantura_churn import fill as VF
    band = {4: VF.GREEN, 3: VF.GREEN_PALE, 2: VF.AMBER, 1: VF.ROSE}
    labels = comp.BYOD_0_30_LABEL if byod else comp.NONBYOD_0_30_LABEL
    t90 = comp.notice_90(byod)
    rows = []
    for t in (4, 3, 2, 1):
        oof, infp = comp.payout("%d-%d" % (t, t90), byod)
        rows.append('<tr><td>Tier %d</td><td style="background:%s">%s</td>'
                    '<td>$%d / $%d</td></tr>' % (t, band[t], labels[t], oof, infp))
    return ('<table><tr><th colspan="3" style="background:%s;color:#fff;font-size:14px">'
            'Churn Tiers — Port %s<br>(paid at 90-day Tier %d)</th></tr>'
            '<tr><th class="wh">Tier</th><th class="wh">0-30 Day</th>'
            '<th class="wh">OOF / INFP $</th></tr>%s</table>'
            % (VF.NAVY_MID, "BYOD" if byod else "Non-BYOD", t90, "".join(rows)))


def summary_png(offices: Sequence[OfficeChurn], today: dt.date, kind: str = "phones",
                out_dir: Path = OUT_DIR, file_name: Optional[str] = None) -> Path:
    """One table: `kind` 'nonbyod' (Tableau's Non-BYOD filter) or 'phones'
    (Non-BYOD + BYOD, the view unfiltered). No Air in either (Carlos
    2026-12-06)."""
    from automations.b2b_metrics.rep_boards import render_table_png
    columns = [b for b, _lo, _hi in BUCKETS]
    rows, d2d, own, none = [], [], [], []
    for o in offices:
        first = o.label.split()[0]
        counts, basis = o.counts(kind)
        if counts is None:
            none.append(first)
            rows.append((o.label, "", False, {b: {"rate": "n/a", "color": ""} for b in columns}))
            continue
        if basis != "tableau":
            own.append(first)
        elif o.source != "NDS":
            d2d.append(first)
        # Tableau buckets its own numbers; only an order-log count depends on
        # how far back our pull reached (no Air on top any more)
        rows.append((o.label, "", False,
                     cells(counts, LOOKBACK_DAYS if basis == "tableau" else o.covered)))
    what = ("Tableau's CHURN RATES view filtered to Non-BYOD (new AT&T phones)" if kind == "nonbyod"
            else "Tableau's CHURN RATES view, Non-BYOD + BYOD (filter on All)")
    sub = ("ICD totals — %s (disconnected/activated lines by activation date: 0-30 Day = "
           "activated 0-30 days ago, 30 Day = 31-60, 60 Day = 61-90, 90 Day = 91-120. %s%s; "
           "Airs not counted, Tableau doesn't count them%s%s)"
           % (today.strftime("%B %d, %Y"), what,
              (" (%s: his office's D2D wireless churn view)" % " & ".join(d2d)) if d2d else "",
              ("; %s: counted off the order log, not on the view" % " & ".join(own)) if own else "",
              ("; n/a = %s: no Non-BYOD number on Tableau" % " & ".join(none)) if none else ""))
    return render_table_png("WIRELESS CHURN — OWNERS (%s)" % KIND_LABEL[kind], sub, columns, rows,
                            out_dir / (file_name or "owner_churn_%s.png" % kind),
                            side_html=tier_chart_html(TIER_CHART_BYOD[kind]))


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


def tableau_views(offices: Sequence[OfficeChurn], today: dt.date, log=print
                  ) -> Dict[str, Dict[str, Dict[str, Dict[str, int]]]]:
    """{'phones' | 'nonbyod': {label: {bucket: {'act', 'disc'}}}}: the ICD
    total phones off Tableau's own churn views, unfiltered (BYODs in, no Air)
    and with the Non-BYOD filter. NDS owners: Smart Circle's CHURNRATES
    ChurnALlExp sliced to the owner. Rafael (D2D): his office's
    WirelessLocalOffice view (locked to RAFAEL HIDALGO). Missing = no view."""
    out: Dict[str, Dict[str, Dict[str, Dict[str, int]]]] = {k: {} for k in KINDS}
    nds = [o for o in offices if o.source == "NDS"]
    if nds:
        from automations.office_metrics import nds_churn as NC
        for kind, url, slug in (("phones", NC.CHURN_VIEW_URL, "all"),
                                ("nonbyod", filtered_url(NC.CHURN_VIEW_URL), "all_nonbyod")):
            path = OUT_DIR / ("nds_churn_view_%s_%s.csv" % (slug, today.isoformat()))
            try:
                if not _fresh(path):
                    _download(url, NC.WORKSHEET, path)
                for o in nds:
                    NC._SLICE_OWNER = o.label
                    tot = NC._parse(path)["office_total"]
                    if tot:
                        out[kind][o.label] = _from_view(tot)
                    else:
                        log("[owner-churn] %s: no rows on the NDS churn view (%s)" % (o.label, kind))
            except Exception as e:  # noqa: BLE001 -- that table says n/a / falls back
                log("[owner-churn] NDS churn view (%s) unavailable (%s: %s)"
                    % (kind, type(e).__name__, str(e)[:120]))
    for o in offices:
        if o.source != "D2D":
            continue
        if "RAFAEL" not in o.label.upper():
            log("[owner-churn] %s: no D2D churn view of his own -- order log" % o.label)
            continue
        from automations.wireless_churn import pull as WL
        for kind, slug in (("phones", "rafael"), ("nonbyod", "rafael_nonbyod")):
            try:
                path = OUT_DIR / ("wireless_churn_%s_%s.csv" % (slug, today.isoformat()))
                if not _fresh(path):
                    if kind == "phones":
                        path.parent.mkdir(parents=True, exist_ok=True)
                        WL.fetch_crosstab(path)
                    else:
                        _download(filtered_url(WL.VIEW_URL), WL.WORKSHEET, path)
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
    """Tableau's numbers onto each office, per table. A Non-BYOD number that
    shows the filter did not take is dropped (the table says n/a)."""
    for o in offices:
        phones = (views.get("phones") or {}).get(o.label)
        non = (views.get("nonbyod") or {}).get(o.label)
        if phones:
            o.views["phones"] = phones
            o.basis = "tableau"
        if non and phones and not _filter_took(phones, non):
            log("[owner-churn] %s: the Non-BYOD view came back the same as the unfiltered one "
                "-- the filter did not take, Non-BYOD left n/a" % o.label)
            non = None
        if non:
            o.views["nonbyod"] = non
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
        force: bool = False) -> int:
    """`thread_ts` (a ts or "today") = the two tables also go in the NDS
    Metrics thread, after the DM, Non-BYOD first; `thread_owners` = only
    those owners on the thread's copies (the DM keeps everyone)."""
    today = today or dt.date.today()
    offices, missing = read_offices(queries, today, log=log)
    if not offices:
        log("[owner-churn] nobody found -- nothing built")
        return 1
    for o in offices:
        log_office(o, log=log)
    if check:
        tableau_check(offices, today, log=log)
    apply_views(offices, tableau_views(offices, today, log=log), log=log)
    paths = {kind: summary_png(offices, today, kind) for kind in KINDS}
    log("[owner-churn] built %s" % ", ".join(str(paths[k]) for k in KINDS))
    if dm:
        dm_table(paths, offices, missing, dm, today, log=log)
    elif not thread_ts:
        log("[owner-churn] no --dm: built only, nothing sent")
    if thread_ts:
        some = offices
        if thread_owners:
            some = OW.pick(offices, thread_owners)
            if not some:
                log("[owner-churn] --thread-owners %s matched nobody -- nothing for the thread"
                    % "; ".join(thread_owners))
                return 0
        for kind in KINDS:
            path = paths[kind]
            if len(some) < len(offices):
                path = summary_png(some, today, kind, file_name="owner_churn_%s_thread.png" % kind)
                log("[owner-churn] thread copy (%s): %s -> %s"
                    % (kind, ", ".join(o.label for o in some), path))
            OW.post_to_todays_thread(path, "\U0001F43A *%s*\nSource: Tableau" % THREAD_TITLES[kind],
                                     thread_ts, today, title=THREAD_TITLES[kind], force=force, log=log)
    return 0


def dm_table(paths: Dict[str, Path], offices: Sequence[OfficeChurn], missing: Sequence[str],
             dm: str, today: dt.date, log=print) -> None:
    """Both tables to the Slack ids in `dm` (Carlos), Non-BYOD first."""
    import os
    from automations.shared import slack_metrics_post as smp
    as_bot = bool(os.environ.get("SLACK_BOT_TOKEN")) or smp.BOT_TOKEN_PATH.exists()
    if not as_bot:
        log("[owner-churn] no Lucy bot token on this machine -- DM from the metrics token")
    who = ", ".join(o.label.split()[0] for o in offices)
    for user in [u.strip() for u in str(dm).split(",") if u.strip()]:
        for kind in KINDS:
            comment = ("\U0001F43A *Wireless Churn (%s) — %s* — %s\nSource: Tableau"
                       % (KIND_LABEL[kind].title().replace("Byod", "BYOD"), who,
                          today.strftime("%B %d, %Y")))
            if missing:
                comment += "\n(not found on Tableau: %s)" % ", ".join(missing)
            path = paths[kind]
            smp.dm_user_with_file(path, user=user, file_name=Path(path).name, comment=comment,
                                  as_bot=as_bot)
        log("[owner-churn] DM'd both churn tables to %s" % user)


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
    dm = None
    if "--dm" in args:
        j = args.index("--dm")
        dm = args[j + 1] if j + 1 < len(args) else None
    return run(queries, dm=dm, log=lambda m: print(m, flush=True),
               check="--tableau-check" in args,
               thread_ts=OW._arg(args, "--thread-ts"),
               thread_owners=OW.names_after(args, "--thread-owners") or None,
               force="--force" in args)
