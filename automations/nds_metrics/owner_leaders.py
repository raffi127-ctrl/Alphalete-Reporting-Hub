"""Other owners' Team Leaderboards -- pages of the Morning Reports PDF.

Carlos 2026-12-14, the morning his own Team Leaderboard went into the file:
"Are you able to include Jairo, Coltens and khalils 'team leader board'?"

Counted exactly like his page (run.week_figures): the same week (Monday = the
week that just closed, Mon-Sun; Tuesday on = this week to date), customers =
tier orders (orders with a port line, a double-tier day twice), lines sold =
apps (port phones + BYODs + Airs), revenue = base comp line by line at the NDS
SOW rates (sow_rates.json, the rates his deposits are paid at). What his page
has that theirs do not: the sold-under moves (his payroll's Payroll Transfers)
-- each owner's lines stay under the login that sold them.

Where: the NDS-SN order log nds_metrics pulls every morning. Only Lucy 1's
Tableau login has every owner's rows (owner_weeks / owner_churn do the same),
and the bundle's folders live on Lucy 2: Lucy 1 counts and hands over the
NUMBERS (owner_churn.encode, a queue row), Lucy 2 draws one page per owner
(leaderboard.render) and drops them as one part, a page each
(text_bundles.config.PAGE_PER_IMAGE). A failure tells the bundle there is no
page today instead of holding the PDF. Scheduled as owner_leaders_pdf.

    lucy rerun nds_metrics_probe --owner-leaders "Khalil Mansour;Colten Wright;Jairo Ruiz" --bundle morning
    ... --bundle-dry      drawn on Lucy 2 and left there, not dropped
    ... --preview-tab     drawn on Lucy 2 into one PDF for the laptop (shared.preview_tab)
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

BUNDLE_PART = "owner_leaders"          # text_bundles.config morning part
DELIVER_FLAG = "--owner-leaders-deliver"
PART_TITLE = "Owners — Team Leaderboards"


def heading(label: str) -> str:
    return "Team Leaderboard — %s" % label


def kicker(label: str) -> str:
    return "%s · SALES PERFORMANCE TIERS" % label.upper()


def file_name(label: str, day: dt.date) -> str:
    return "owner_leaderboard_%s_%s.png" % (re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_"),
                                           day.isoformat())


def read(queries: Sequence[str], today: dt.date, log=print, nds_path: Optional[Path] = None
         ) -> Tuple[dt.date, dt.date, List[dict], List[str]]:
    """-> (monday, asof, [{label, reps}], queries not found) off the NDS-SN export."""
    from automations.nds_metrics import owner_weeks as OW
    from automations.nds_metrics import run as NM
    from automations.office_metrics import nds_orderlog as NO
    if nds_path is None:
        nds_path = NM.pull(today, log=log)
    cols, data, i_owner = OW.load_export(NO._read_csv(nds_path), log=log)
    owners, missing = [], []
    monday = asof = None
    for q in queries:
        rows, hit = OW.office_rows(cols, data, i_owner, q)
        if len(hit) != 1 or not rows:
            log("[owner-leaders] %r: %s -- left off"
                % (q, "%d owners match" % len(hit) if hit else "not on the NDS export"))
            missing.append(q)
            continue
        monday, asof, reps = NM.week_figures(cols, rows, today, log=log)
        label = OW._label(q, hit[0])
        owners.append({"label": label, "reps": reps})
        log("[owner-leaders] %s: week %s-%s, %d rep(s), %d customer(s), %d line(s), $%s"
            % (label, monday.strftime("%m/%d"), asof.strftime("%m/%d"), len(reps),
               sum(r["customers"] for r in reps), sum(r["lines"] for r in reps),
               format(int(round(sum(r["revenue"] for r in reps))), ",")))
    if monday is None:
        from automations.nds_metrics import revenue_extras as RX
        from automations.vantura_revenue_board.run import week_of
        asof = RX.board_day(today)
        monday = week_of(asof)
    return monday, asof, owners, missing


def to_payload(owners: Sequence[dict], monday: dt.date, asof: dt.date, today: dt.date,
               missing: Sequence[str] = ()) -> dict:
    return {"day": today.isoformat(), "monday": monday.isoformat(), "asof": asof.isoformat(),
            "missing": list(missing),
            "owners": [{"label": o["label"],
                        "reps": [[r["rep"], int(r["customers"]), int(r["lines"]), round(float(r["revenue"]), 2)]
                                 for r in o["reps"]]} for o in owners]}


def from_payload(p: dict) -> Tuple[List[dict], dt.date, dt.date, dt.date]:
    owners = [{"label": o["label"],
               "reps": [{"rep": r[0], "customers": int(r[1]), "lines": int(r[2]), "revenue": float(r[3])}
                        for r in o.get("reps") or []]} for o in p.get("owners") or []]
    return (owners, dt.date.fromisoformat(p["monday"]), dt.date.fromisoformat(p["asof"]),
            dt.date.fromisoformat(p["day"]))


def hand_off(payload: dict, log=print) -> None:
    """The numbers to the machine that keeps the bundle (drawn right here when this is it)."""
    from automations.nds_metrics import owner_churn as OC
    if OC._this_machine() == OC.BUNDLE_HOME:
        deliver(payload, log)
        return
    from automations.day_orchestrator import mini_control as mc
    mc.enqueue("rerun", "nds_metrics_probe %s %s" % (DELIVER_FLAG, OC.encode(payload)),
               by="owner_leaders", machine=OC.BUNDLE_HOME, auto=True)
    log("[owner-leaders] handed the %s pages to %s" % (payload.get("bundle"), OC.BUNDLE_HOME))


def no_page(bundle: str, today: dt.date, why: str, log=print, dry: bool = False) -> None:
    try:
        hand_off({"bundle": bundle, "day": today.isoformat(), "none": why, "dry": dry}, log)
    except Exception as e:  # noqa: BLE001
        log("[owner-leaders] could not say there is no page today (%s)" % e)


def draw(owners: Sequence[dict], monday: dt.date, asof: dt.date, day: dt.date) -> List[Path]:
    """One leaderboard picture per owner, in the asked order."""
    from automations.nds_metrics import leaderboard as LB
    from automations.nds_metrics.run import OUT_DIR, tier_bands
    th = [thr for thr, _rate in tier_bands()]
    final = day.weekday() == 0
    through = LB.through_day(day, asof)
    return [LB.render(o["reps"], monday, through, final, OUT_DIR / file_name(o["label"], day),
                      thresholds=th, kicker=kicker(o["label"])) for o in owners]


def deliver(payload: dict, log=print) -> int:
    """On Lucy 2: draw the pages from the handed-over numbers and drop them into
    the bundle (a page each); a 'none' payload or a failed draw marks the part
    empty. dry = drawn and left here; preview = one PDF to the laptop."""
    from automations.text_bundles import config as BC
    from automations.text_bundles import store as BS
    bundle = payload.get("bundle") or "morning"
    dry, preview = bool(payload.get("dry")), bool(payload.get("preview"))
    day = dt.date.fromisoformat(payload["day"])

    def none(why):
        if not (dry or preview):
            BS.mark_none(bundle, BUNDLE_PART, day, why)
        log("[owner-leaders] no %s pages today (%s)%s"
            % (bundle, why, " -- not marked (dry / preview)" if (dry or preview) else ""))
    if payload.get("none") or not payload.get("owners"):
        none(payload.get("none") or "no owners in the payload")
        return 0 if payload.get("none") else 1
    owners, monday, asof, day = from_payload(payload)
    try:
        paths = draw(owners, monday, asof, day)
    except Exception as e:  # noqa: BLE001
        none("%s: %s" % (type(e).__name__, str(e)[:120]))
        raise
    heads = [heading(o["label"]) for o in owners]
    if preview:
        from automations.shared import preview_tab as PT
        from automations.text_bundles import pdf as PDF
        out = paths[0].parent / ("owner_leaderboards_%s preview.pdf" % day.isoformat())
        PDF.build([(h, "", [p]) for h, p in zip(heads, paths)], out)
        PT.upload(out, log=log)
        return 0
    if dry:
        log("[owner-leaders] DRY: drew %s, not dropped" % ", ".join(p.name for p in paths))
        return 0
    log("[owner-leaders] dropped into the %s bundle: %s"
        % (bundle, BS.drop(BC.token(bundle, BUNDLE_PART), "\n".join(heads), paths)))
    return 0


def deliver_entry(args: Sequence[str]) -> int:
    """probe.py's --owner-leaders-deliver <payload>."""
    from automations.nds_metrics import owner_churn as OC
    args = list(args)
    return deliver(OC.decode(args[args.index(DELIVER_FLAG) + 1]), log=lambda m: print(m, flush=True))


def run(queries: Sequence[str], today: Optional[dt.date] = None, log=print, bundle: Optional[str] = None,
        dry: bool = False, preview: bool = False) -> int:
    today = today or dt.date.today()
    bundle = bundle or "morning"
    try:
        monday, asof, owners, missing = read(queries, today, log=log)
    except Exception as e:  # noqa: BLE001 -- the PDF must not wait on pages that never come
        if not preview:
            no_page(bundle, today, "%s: %s" % (type(e).__name__, str(e)[:120]), log, dry=dry)
        raise
    if not owners:
        log("[owner-leaders] nobody found -- no pages")
        if not preview:
            no_page(bundle, today, "nobody on the NDS export", log, dry=dry)
        return 1
    hand_off(dict(to_payload(owners, monday, asof, today, missing), bundle=bundle, dry=dry,
                  preview=preview), log)
    return 0


def entry(args: Sequence[str]) -> int:
    """probe.py's --owner-leaders "A;B;C" [--bundle morning] [--bundle-dry] [--preview-tab]."""
    args = list(args)
    i = args.index("--owner-leaders")
    words = []
    for a in args[i + 1:]:
        if a.startswith("--"):
            break
        words.append(a.strip("'\""))
    queries = [q.strip() for q in re.split(r"[;,]", " ".join(words)) if q.strip()]
    if not queries:
        print("[owner-leaders] usage: --owner-leaders \"Khalil Mansour;Colten Wright;Jairo Ruiz\" [--bundle morning]")
        return 2
    bundle = None
    if "--bundle" in args:
        j = args.index("--bundle")
        bundle = args[j + 1] if j + 1 < len(args) else None
    return run(queries, log=lambda m: print(m, flush=True), bundle=bundle,
               dry="--bundle-dry" in args, preview="--preview-tab" in args)
