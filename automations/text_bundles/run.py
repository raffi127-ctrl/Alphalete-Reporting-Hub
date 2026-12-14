"""Send today's text bundles as one PDF each (see config.py for the why).

    python -m automations.text_bundles.run --due            # what launchd runs
    python -m automations.text_bundles.run --bundle morning # DRY RUN: what would go
    python -m automations.text_bundles.run --bundle weeks --send --final
    ... --dm U046G04P5LG   Slack-DM the PDF instead of texting (preview)
    ... --bundle morning --reopen   it went out short: the parts still coming wait
                           for one full resend (--send --final) instead of
                           each texting alone
    ... --dm U... --with activation_combined=output/nds_metrics/x.png
                           the preview with that picture on that page (a page
                           being added: its report has not dropped it yet, or
                           rebuilt since the PDF went: add --tag updated)

--due: for each bundle whose tick is this minute (+-7), send if every part
expected today has arrived, or if this is its LAST tick (then whatever is
there). Once per bundle per day (store SENT marker; --force resends).
Never touches Messages itself: it writes a manifest + outbox ticket and the
Lucy 2 poller texts it, like every other report. Python 3.9-safe.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.text_bundles import config as C
from automations.text_bundles import pdf as PDF
from automations.text_bundles import store as ST


def _log(m: str) -> None:
    print("[bundles] " + m, flush=True)


def due(now: dt.datetime, slack_min: int = 7) -> List[Tuple[str, bool]]:
    """[(bundle, is_final_tick)] whose tick is within `slack_min` of now."""
    out = []
    for name, b in C.BUNDLES.items():
        if now.weekday() not in b["weekdays"]:
            continue
        ticks = b["ticks"]
        for i, (h, m) in enumerate(ticks):
            t = now.replace(hour=h, minute=m, second=0, microsecond=0)
            if abs((now - t).total_seconds()) <= slack_min * 60:
                out.append((name, i == len(ticks) - 1))
                break
    return out


def missing(bundle: str, got: Dict, day: dt.date) -> List[str]:
    """Labels of today's expected parts that have not arrived. A part marked
    none today (store.mark_none) is not waited for."""
    return [label for pid, label, days in C.BUNDLES[bundle]["parts"]
            if day.weekday() in days and pid not in got
            and not ST.is_none(bundle, pid, day)]


def nothing_today(bundle: str, got: Dict, day: dt.date) -> List[str]:
    """Parts that told the bundle they have nothing to show today."""
    return [pid for pid, _label, _days in C.BUNDLES[bundle]["parts"]
            if pid not in got and ST.is_none(bundle, pid, day)]


def _teams_part(day: dt.date) -> Optional[Dict]:
    """The NDS Sales Board's Teams box, shot now (the weeks bundle)."""
    try:
        from automations.sales_boards.teams_box import render_teams_box
        png = render_teams_box("NDS Sales Board",
                               ST.bundle_dir("weeks", day) / "teams__0.png", log=_log)
        return {"text": "", "images": [str(png)]}
    except Exception as e:  # noqa: BLE001 -- the tables still go out
        _log("teams box failed (%s: %s) -- PDF without it" % (type(e).__name__, str(e)[:160]))
        return None


def _today() -> dt.date:
    return dt.date.today()


# The morning PDF's NDS Sales Board pages (config "morning"; nds_metrics section ids).
BOARD_PAGES = ("day_board", "week_board", "pct_on_board", "teams_board")
BOARD_TAB = "NDS Sales Board"


def board_pages(day: dt.date) -> Dict[str, Path]:
    """{part: picture} for BOARD_PAGES (Carlos 2026-12-11: "add those to the
    morning file that you sent out on the A players text chain and the leaders
    text chain").

    They are the NDS Metrics thread's own pictures, built on this machine a few
    minutes before (nds_metrics OUT_DIR, named by date). One that is not there
    is shot here: the NDS run waits on AT&T's data, the sales board does not. A
    board that cannot be shot is left out, never the PDF.

    MONDAY: none. The board rolls to the new week before the PDF goes (12/7:
    both daily boards failed, "no numeric Sunday cells"), so all four are blank."""
    if day.weekday() == 0:
        _log("sales board pages: none on a Monday (the board just rolled to the new week)")
        return {}
    from automations.nds_metrics.run import OUT_DIR
    out: Dict[str, Path] = {}
    for pid in BOARD_PAGES:
        p = OUT_DIR / ("nds_%s_%s.png" % (pid, day.isoformat()))
        if p.exists() and p.stat().st_size > 0:
            out[pid] = p
    need = [pid for pid in BOARD_PAGES if pid not in out]
    if not need or day != _today():
        return out
    d = ST.bundle_dir("morning", day)
    d.mkdir(parents=True, exist_ok=True)
    shoot = {"pct_on_board": _shoot_pct, "teams_board": _shoot_teams}
    for pid in need:
        try:
            got = shoot[pid](d) if pid in shoot else _shoot_days(day, d)[pid]
            if not got:
                raise RuntimeError("nobody has a number for that day")
            out[pid] = Path(got)
            _log("sales board pages: %s was not built this morning -- shot now" % pid)
        except Exception as e:  # noqa: BLE001 -- the other pages still go
            _log("sales board pages: %s failed (%s: %s) -- PDF without it"
                 % (pid, type(e).__name__, str(e)[:160]))
    return out


def _shoot_days(day: dt.date, d: Path) -> Dict[str, Optional[Path]]:
    """Yesterday's board and the week to date, on a temp tab of our own name:
    the NDS run may be shooting the same two at this moment."""
    from automations.nds_metrics import board_shots as BS
    BS.TEMP_TAB = "_nds_shots_tmp_pdf"
    got = BS.render(day, d, log=_log)
    return {"day_board": got["day"], "week_board": got["week"]}


def _shoot_pct(d: Path) -> Path:
    from automations.sales_boards.pct_block import render_pct_block
    return render_pct_block(BOARD_TAB, d / "pct_on_board.png", log=_log)


def _shoot_teams(d: Path) -> Path:
    from automations.sales_boards.teams_box import render_teams_box
    return render_teams_box(BOARD_TAB, d / "teams_board.png", log=_log)


def assemble(bundle: str, day: dt.date, extra: Optional[Dict[str, Path]] = None
             ) -> Tuple[List[Tuple[str, str, List[str]]], Dict]:
    got = ST.parts(bundle, day)
    for pid, png in (extra or {}).items():                 # board_pages, or --with (that preview only): nothing dropped
        got[pid] = {"text": "", "images": [str(png)]}
    if bundle == "weeks" and any(k in got for k in ("nds_week1", "vz_week1", "nds_weeks", "vz_weeks")):
        t = _teams_part(day)
        if t:
            got["teams"] = t
    pages = []
    for pid, label, _days in C.BUNDLES[bundle]["parts"]:
        rec = got.get(pid)
        if not rec or not (rec.get("images") or (rec.get("text") or "").strip()):
            continue
        text = rec.get("text") or ""
        # A picture's text is just its caption: use it as the heading.
        if rec.get("images") and "\n" not in text.strip():
            heading, body = (text.strip() or label), ""
        else:
            heading, body = label, text
        pages.append((heading, body, rec.get("images") or []))
    return pages, got


def fetch_tracker(day: dt.date, now: dt.datetime) -> bool:
    """Today's NDS Tracker from the Country Trackers thread into the morning
    bundle (config.FETCHABLE), plus tracker_texts' .sent marker. False while
    it has not posted (the late path still texts it when its capture lands)."""
    try:
        from automations.nds_metrics import tracker_copy as TC
        png = TC.fetch(day, log=_log)
    except Exception as e:  # noqa: BLE001 -- not up yet / Slack hiccup
        _log("tracker not fetched from Slack (%s: %s)" % (type(e).__name__, str(e)[:120]))
        return False
    from automations.tracker_texts import config as TT
    from automations.tracker_texts import run as TR
    ST.drop(C.token("morning", "tracker"), TT.caption({"title": "NDS Tracker"}, day), [png], now=now)
    ST.mark_fetched("morning", "tracker", day, now.isoformat(timespec="seconds"))
    try:
        m = TR._sent_marker("nds", day)
        m.parent.mkdir(parents=True, exist_ok=True)
        if not m.exists():
            m.write_text("%s (text_bundles took it from Slack)" % now.isoformat(timespec="seconds"))
    except OSError:
        pass
    _log("tracker: its text never came -- took today's from the Country Trackers thread")
    return True


def send_bundle(bundle: str, day: dt.date, *, final: bool, send: bool,
                force: bool = False, dm: Optional[str] = None,
                now: Optional[dt.datetime] = None, extra: Optional[Dict[str, Path]] = None,
                tag: str = "preview") -> int:
    """`now` (the --due ticks) turns on the Slack fetch of a FETCHABLE part.
    `extra` (--with) = {part: picture} for a preview; a real send refuses it.
    `tag` = the word on that copy's name and message."""
    if extra and send and not dm:
        raise ValueError("--with is for a preview (--dm or a dry run)")
    b = C.BUNDLES[bundle]
    if ST.is_sent(bundle, day) and not force and not dm and not extra:
        _log("%s: already sent today -- nothing to do" % bundle)
        return 0
    pages, got = assemble(bundle, day, extra=extra)
    gap = missing(bundle, got, day)
    if (send and now is not None and (bundle, "tracker") in C.FETCHABLE and "tracker" not in got
            and now.time() >= dt.time(*C.FETCH_FROM) and fetch_tracker(day, now)):
        pages, got = assemble(bundle, day)
        gap = missing(bundle, got, day)
    none_today = nothing_today(bundle, got, day)
    _log("%s: have %s; missing %s%s" % (bundle, sorted(got) or "nothing", gap or "nothing",
                                        "; nothing today: %s" % none_today if none_today else ""))
    if gap and not final and not force and not extra:
        _log("%s: waiting for the missing part(s) -- next tick" % bundle)
        return 0
    if bundle == "morning":
        try:
            boards = {pid: png for pid, png in board_pages(day).items() if pid not in (extra or {})}
        except Exception as e:  # noqa: BLE001 -- never the PDF
            _log("sales board pages failed (%s: %s) -- PDF without them" % (type(e).__name__, str(e)[:160]))
            boards = {}
        if boards:
            _log("%s: sales board pages: %s" % (bundle, ", ".join(boards)))
            pages, _got = assemble(bundle, day, extra={**boards, **(extra or {})})
    if not pages:
        _log("%s: nothing arrived today -- no PDF" % bundle)
        if send:
            ST.mark_sent(bundle, day, "empty")
        return 0
    title = "%s — %s %d" % (b["label"], day.strftime("%B"), day.day)
    out = ST.bundle_dir(bundle, day) / ("%s %s%s.pdf" % (b["label"], day.strftime("%-m-%-d"), " " + tag if extra else ""))
    PDF.build(pages, out)
    _log("%s: built %s (%d page(s))" % (bundle, out.name, len(pages)))
    if dm:
        from automations.shared import slack_metrics_post as smp
        smp.dm_user_with_file(out, user=dm, comment=title + (" (%s)" % tag if extra else ""), file_name=out.name)
        _log("%s: DM'd to %s (texted nobody)" % (bundle, dm))
        return 0
    if not send:
        _log("%s: DRY RUN -- would text %r to %s" % (bundle, title, b["groups"]))
        return 0
    from automations.b2b_dispositions import run as bd_run
    from automations.b2b_dispositions import text_post as tp
    from automations.day_orchestrator import text_outbox as tob
    spec = {"kind": C.kind(bundle), "title": title,
            "by_campaign": {C.TEXT_CAMPAIGN: [str(out)]}}
    if not tp.spec_has_routes(spec):
        _log("%s: no route for %s/%s -- not queued" % (bundle, C.TEXT_CAMPAIGN, spec["kind"]))
        return 1
    mp = tp.write_manifest(spec, bd_run.OUTPUT_DIR / day.isoformat(),
                           "%s-%s" % (spec["kind"], dt.datetime.now().strftime("%H%M")))
    tob.drop(mp, by="text_bundles", day=day.isoformat())
    ST.mark_sent(bundle, day, "%d pages%s" % (len(pages), " (missing: %s)" % ", ".join(gap) if gap else ""))
    _log("%s: queued %s for %s" % (bundle, mp.name, b["groups"]))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--due", action="store_true", help="send the bundle(s) due now")
    ap.add_argument("--bundle", choices=sorted(C.BUNDLES))
    ap.add_argument("--send", action="store_true", help="queue the text (default: dry run)")
    ap.add_argument("--final", action="store_true", help="send even with parts missing")
    ap.add_argument("--force", action="store_true", help="resend today's")
    ap.add_argument("--date", help="YYYY-MM-DD (default today)")
    ap.add_argument("--dm", default=None, metavar="U...")
    ap.add_argument("--with", dest="extra", action="append", default=[], metavar="PART=PICTURE",
                    help="preview only: that picture on that page (--dm or a dry run)")
    ap.add_argument("--tag", default="preview", help="with --with: the word on the copy's name (updated, preview)")
    ap.add_argument("--reopen", action="store_true",
                    help="today's bundle went out short: keep the late parts for one full "
                         "resend (--send --final) instead of texting each alone")
    a = ap.parse_args(argv)
    if a.extra and (a.due or (a.send and not a.dm)):
        ap.error("--with is for a preview: --dm or a dry run")
    extra = {}
    for spec in a.extra:
        pid, _, pic = spec.partition("=")
        if not a.bundle or pid not in [p[0] for p in C.BUNDLES[a.bundle]["parts"]] or not Path(pic).exists():
            ap.error("--with %s: no such page in %s, or no such picture" % (spec, a.bundle))
        extra[pid] = Path(pic)
    now = dt.datetime.now()
    day = dt.date.fromisoformat(a.date) if a.date else now.date()
    if a.reopen:
        if not a.bundle or a.send or a.due:
            ap.error("--reopen takes --bundle only (send afterwards with --send)")
        _log(ST.reopen(a.bundle, day))
        return 0
    if a.due:
        todo = due(now)
        if not todo:
            _log("no bundle due at %s" % now.strftime("%H:%M"))
            return 0
        rc = 0
        for name, final in todo:
            rc |= send_bundle(name, day, final=final, send=True, force=a.force, now=now)
        return rc
    if not a.bundle:
        ap.error("--bundle or --due")
    return send_bundle(a.bundle, day, final=a.final, send=a.send, force=a.force, dm=a.dm, extra=extra, tag=a.tag)


if __name__ == "__main__":
    sys.exit(main())
