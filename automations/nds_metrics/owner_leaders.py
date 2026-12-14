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

The NDS Metrics thread too (Carlos 2026-12-14: "this team leads board can you
also send on the nds metrics thread now for last week and then every
morning"): one reply, a picture per owner, right after his own leaderboard.
Two triggers, like the NDS Tracker (tracker_copy): the pages are drawn ~6am,
before the thread opens, so the morning thread posts them at their slot
(run.AT_POST_TIME); pages drawn after the thread opened post themselves at
the end (deliver -> copy_to_thread). The thread's state file + a look at its
replies keep it to one copy a day.

    lucy rerun nds_metrics_probe --owner-leaders "Khalil Mansour;Colten Wright;Jairo Ruiz" --bundle morning
    ... --bundle-dry      drawn on Lucy 2 and left there, not dropped
    ... --preview-tab     drawn on Lucy 2 into one PDF for the laptop (shared.preview_tab)
    ... --thread-only     drawn on Lucy 2 and put in today's NDS Metrics thread only (no PDF page)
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
SID = "owner_leaders"                  # nds_metrics.run SECTIONS / AT_POST_TIME
EMOJI = "\U0001F3C6"
FILE_PREFIX = "owner_leaderboard_"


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


def manifest_path(day: dt.date) -> Path:
    from automations.nds_metrics.run import OUT_DIR
    return OUT_DIR / ("owner_leaders_%s.json" % day.isoformat())


def save_manifest(day: dt.date, paths: Sequence[Path], heads: Sequence[str]) -> Path:
    """What deliver drew today, in order -- what the thread copy posts."""
    import json
    mp = manifest_path(day)
    mp.parent.mkdir(parents=True, exist_ok=True)
    mp.write_text(json.dumps({"day": day.isoformat(), "paths": [str(x) for x in paths],
                              "heads": list(heads)}))
    return mp


def todays_pictures(day: dt.date) -> List[Path]:
    """Today's drawn pages (deliver's manifest), only those still on disk."""
    import json
    mp = manifest_path(day)
    try:
        got = json.loads(mp.read_text()) if mp.exists() else {}
    except (OSError, ValueError):
        return []
    if got.get("day") != day.isoformat():
        return []
    return [Path(x) for x in got.get("paths") or [] if Path(x).exists()]


def is_our_reply(m: dict) -> bool:
    """A thread reply carrying these pages: the bold title in its caption, or
    -- an upload's text can come back empty -- one of their file names."""
    from automations.nds_metrics.tracker_copy import _unescape
    if ("*%s*" % PART_TITLE) in _unescape(m.get("text")):
        return True
    return any((f.get("name") or "").startswith(FILE_PREFIX) for f in (m.get("files") or []))


def _mark_posted(sp: Path) -> None:
    import json
    state = json.loads(sp.read_text()) if sp.exists() else {}
    posted = state.setdefault("posted", [])
    if SID not in posted:
        posted.append(SID)
    sp.write_text(json.dumps(state))


def copy_to_thread(today: Optional[dt.date] = None, *, client=None, log=print,
                   force: bool = False, dry_run: bool = False) -> str:
    """Put today's owners' leaderboards in today's NDS Metrics thread, once.

    -> 'posted', 'already' (in the thread), 'no-thread' (it hasn't opened; the
    morning run posts them at their slot), 'not-yet' (not drawn today; deliver
    posts them when they are) or 'would-post' (dry_run). Raises only on a real
    Slack error; every caller catches it. Runs on Lucy 2, where the thread's
    state file lives (nds_metrics.run.post_thread opens the thread there)."""
    import json
    from automations.nds_metrics import run as R
    from automations.nds_metrics import tracker_copy as TC
    today = today or dt.date.today()
    channel = R.CHANNEL[1]
    sp = R._state_path(today)
    # the tracker copy's lock: both read-modify-write the thread's state file
    with TC._lock(R.OUT_DIR / ".nds_tracker.lock"):
        state = json.loads(sp.read_text()) if sp.exists() else {}
        ts = state.get("ts")
        if not ts:
            return "no-thread"
        if SID in (state.get("posted") or []) and not force:
            return "already"
        client = client or TC._client()
        if not force:
            resp = client.conversations_replies(channel=channel, ts=ts, limit=200)
            if any(is_our_reply(m) for m in resp.get("messages", []) or [] if m.get("ts") != ts):
                if not dry_run:
                    _mark_posted(sp)
                return "already"
        paths = todays_pictures(today)
        if not paths:
            return "not-yet"
        cap = R.caption(SID, EMOJI, PART_TITLE)
        if dry_run:
            log("[owner-leaders] thread DRY: would post %s as %r" % (", ".join(x.name for x in paths), cap))
            return "would-post"
        client.files_upload_v2(channel=channel, thread_ts=ts, initial_comment=cap,
                               file_uploads=[{"file": str(x), "filename": x.name} for x in paths])
        _mark_posted(sp)
        log("[owner-leaders] posted in the NDS Metrics thread %s: %s"
            % (ts, ", ".join(x.name for x in paths)))
        return "posted"


def deliver(payload: dict, log=print) -> int:
    """On Lucy 2: draw the pages from the handed-over numbers and drop them into
    the bundle (a page each); a 'none' payload or a failed draw marks the part
    empty. dry = drawn and left here; preview = one PDF to the laptop;
    thread_only = no PDF page, today's NDS Metrics thread only. Every real
    delivery then tries the thread: posted now if it is already open,
    otherwise the morning thread posts the pages at their slot."""
    from automations.text_bundles import config as BC
    from automations.text_bundles import store as BS
    bundle = payload.get("bundle") or "morning"
    dry, preview = bool(payload.get("dry")), bool(payload.get("preview"))
    thread_only = bool(payload.get("thread_only"))
    day = dt.date.fromisoformat(payload["day"])
    quiet = dry or preview or thread_only

    def none(why):
        if not quiet:
            BS.mark_none(bundle, BUNDLE_PART, day, why)
        log("[owner-leaders] no %s pages today (%s)%s"
            % (bundle, why, " -- not marked (dry / preview / thread only)" if quiet else ""))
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
    save_manifest(day, paths, heads)
    if not thread_only:
        log("[owner-leaders] dropped into the %s bundle: %s"
            % (bundle, BS.drop(BC.token(bundle, BUNDLE_PART), "\n".join(heads), paths)))
    try:
        res = copy_to_thread(day, log=log)
    except Exception as e:  # noqa: BLE001 -- the PDF page is already in
        log("[owner-leaders] NDS Metrics thread FAILED: %s: %s" % (type(e).__name__, str(e)[:160]))
        return 1 if thread_only else 0
    log("[owner-leaders] NDS Metrics thread: %s" % res)
    return 1 if thread_only and res not in ("posted", "already") else 0


def deliver_entry(args: Sequence[str]) -> int:
    """probe.py's --owner-leaders-deliver <payload>."""
    from automations.nds_metrics import owner_churn as OC
    args = list(args)
    return deliver(OC.decode(args[args.index(DELIVER_FLAG) + 1]), log=lambda m: print(m, flush=True))


def run(queries: Sequence[str], today: Optional[dt.date] = None, log=print, bundle: Optional[str] = None,
        dry: bool = False, preview: bool = False, thread_only: bool = False) -> int:
    today = today or dt.date.today()
    bundle = bundle or "morning"
    tell_bundle = not (preview or thread_only)
    try:
        monday, asof, owners, missing = read(queries, today, log=log)
    except Exception as e:  # noqa: BLE001 -- the PDF must not wait on pages that never come
        if tell_bundle:
            no_page(bundle, today, "%s: %s" % (type(e).__name__, str(e)[:120]), log, dry=dry)
        raise
    if not owners:
        log("[owner-leaders] nobody found -- no pages")
        if tell_bundle:
            no_page(bundle, today, "nobody on the NDS export", log, dry=dry)
        return 1
    hand_off(dict(to_payload(owners, monday, asof, today, missing), bundle=bundle, dry=dry,
                  preview=preview, thread_only=thread_only), log)
    return 0


def entry(args: Sequence[str]) -> int:
    """probe.py's --owner-leaders "A;B;C" [--bundle morning] [--bundle-dry] [--preview-tab]
    [--thread-only]."""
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
               dry="--bundle-dry" in args, preview="--preview-tab" in args,
               thread_only="--thread-only" in args)
