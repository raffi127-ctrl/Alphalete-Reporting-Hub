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
    none today (store.mark_none) is not waited for. A bundle with a `base` (the
    1pm redo) waits for its OWN copy of each: the base's would make every early
    tick look complete."""
    if C.BUNDLES[bundle].get("base"):
        got = ST.parts(bundle, day)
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


def board_pages(day: dt.date, reshoot: bool = False) -> Dict[str, Path]:
    """{part: picture} for BOARD_PAGES (Carlos 2026-12-11: "add those to the
    morning file that you sent out on the A players text chain and the leaders
    text chain").

    They are the NDS Metrics thread's own pictures, built on this machine a few
    minutes before (nds_metrics OUT_DIR, named by date). One that is not there
    is shot here: the NDS run waits on AT&T's data, the sales board does not. A
    board that cannot be shot is left out, never the PDF.

    MONDAY: last week's final (Carlos 2026-12-14: "Yes I want last weeks final
    numbers on Monday"). The board rolls at 05:15, before the PDF, so every
    Monday shot comes off a copy rewound to the week that just closed
    (nds_metrics.board_shots.week_tab); until 12/14 Monday had none."""
    from automations.nds_metrics.run import OUT_DIR
    out: Dict[str, Path] = {}
    for pid in BOARD_PAGES:
        p = OUT_DIR / ("nds_%s_%s.png" % (pid, day.isoformat()))
        if p.exists() and p.stat().st_size > 0 and not reshoot:   # reshoot: a preview shoots them fresh
            out[pid] = p
    need = [pid for pid in BOARD_PAGES if pid not in out]
    if not need or day != _today():
        return out
    d = ST.bundle_dir("morning", day)
    d.mkdir(parents=True, exist_ok=True)
    shoot = {"pct_on_board": _shoot_pct, "teams_board": _shoot_teams}
    for pid in need:
        try:
            got = shoot[pid](d, day) if pid in shoot else _shoot_days(day, d)[pid]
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


def _shoot_pct(d: Path, day: dt.date) -> Path:
    from automations.nds_metrics import board_shots as BS
    from automations.sales_boards.pct_block import render_pct_block
    with BS.week_tab(day, log=_log) as tab:        # Monday: last week's final
        return BS.retry_export(render_pct_block, tab, d / "pct_on_board.png", log=_log)


def _shoot_teams(d: Path, day: dt.date) -> Path:
    from automations.nds_metrics import board_shots as BS
    from automations.sales_boards.teams_box import render_teams_box
    with BS.week_tab(day, log=_log) as tab:        # Monday: last week's final
        return BS.retry_export(render_teams_box, tab, d / "teams_board.png", log=_log)


# Monday's board pages are last week's final: their page titles say so.
MONDAY_TITLES = {"day_board": "NDS Sales Board — Sunday (last day of the week)",
                 "week_board": "NDS Sales Board — Last Week, Final",
                 "pct_on_board": "NDS % On Board — Last Week",
                 "teams_board": "NDS Teams Board — Last Week"}


def assemble(bundle: str, day: dt.date, extra: Optional[Dict[str, Path]] = None
             ) -> Tuple[List[Tuple[str, str, List[str]]], Dict]:
    pp, got = _assemble(bundle, day, extra=extra)
    return [p[1:] for p in pp], got


def _assemble(bundle: str, day: dt.date, extra: Optional[Dict[str, Path]] = None
              ) -> Tuple[List[Tuple[str, str, str, List[str]]], Dict]:
    """assemble(), each page led by the part it came from. A bundle with a
    `base` fills every page it has not got from the base's folder (the 1pm redo:
    the morning's file), each marked "from_base"."""
    got = ST.parts(bundle, day)
    base = C.BUNDLES[bundle].get("base")
    if base:
        for pid, rec in ST.parts(base, day).items():
            if pid not in got:
                got[pid] = dict(rec, from_base=base)
    for pid, png in (extra or {}).items():                 # board_pages, or --with (that preview only): nothing dropped
        title = ""
        if isinstance(png, tuple):                         # (picture, page title)
            png, title = png
        got[pid] = {"text": title, "images": [str(png)]}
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
        if (bundle, pid) in C.PAGE_PER_IMAGE and len(rec.get("images") or []) > 1:
            heads = [h.strip() for h in text.split("\n") if h.strip()]
            for k, img in enumerate(rec["images"]):
                pages.append((pid, heads[k] if k < len(heads) else label, "", [img]))
            continue
        # A picture's text is just its caption: use it as the heading.
        if rec.get("images") and "\n" not in text.strip():
            heading, body = (text.strip() or label), ""
        else:
            heading, body = label, text
        pages.append((pid, heading, body, rec.get("images") or []))
    return pages, got


def variants(bundle: str, pp: List[Tuple[str, str, str, List[str]]]) -> List[Tuple[List[str], List, str]]:
    """[(chats, pages, folder)] -- one PDF per set of chats. A page in
    config.GROUP_ONLY goes only to its chats; with none of those in today's
    bundle it is the one PDF for every chat, as before (folder "")."""
    groups = C.BUNDLES[bundle]["groups"]
    only = {pid: allowed for (bn, pid), allowed in C.GROUP_ONLY.items() if bn == bundle}
    if not any(p[0] in only for p in pp):
        return [(list(groups), [p[1:] for p in pp], "")]
    by: Dict[Tuple[int, ...], List[str]] = {}
    for g in groups:
        ids = tuple(i for i, p in enumerate(pp) if p[0] not in only or g in only[p[0]])
        by.setdefault(ids, []).append(g)
    if len(by) == 1:
        return [(list(groups), [p[1:] for p in pp], "")]
    return [(gs, [pp[i][1:] for i in ids], C.GROUP_KIND[gs[0]]) for ids, gs in by.items()]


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
                tag: str = "preview", preview_tab: bool = False, reshoot_boards: bool = False,
                note: str = "") -> int:
    """`now` (the --due ticks) turns on the Slack fetch of a FETCHABLE part.
    `extra` (--with) = {part: picture} for a preview; a real send refuses it.
    `tag` = the word on that copy's name and message. `preview_tab` = build the
    PDF with whatever arrived and hand it to the laptop session through the
    control sheet (shared.preview_tab; Carlos 2026-12-14: "Send me the preview
    here not on slack") -- texts nobody, DMs nobody. `note` (--note) = words
    after the date on the message and, up to its first comma, the file's name:
    a second file the same day says what it is (Carlos 2026-12-15: the morning
    file off SaraPlus while Tableau was down, then again off Tableau)."""
    if extra and send and not (dm or preview_tab):
        raise ValueError("--with is for a preview (--preview-tab, --dm or a dry run)")
    if preview_tab:
        send, final = False, True
    b = C.BUNDLES[bundle]
    if ST.is_sent(bundle, day) and not force and not dm and not extra and not preview_tab:
        _log("%s: already sent today -- nothing to do" % bundle)
        return 0
    pp, got = _assemble(bundle, day, extra=extra)
    gap = missing(bundle, got, day)
    if (send and now is not None and (bundle, "tracker") in C.FETCHABLE and "tracker" not in got
            and now.time() >= dt.time(*C.FETCH_FROM) and fetch_tracker(day, now)):
        pp, got = _assemble(bundle, day)
        gap = missing(bundle, got, day)
    none_today = nothing_today(bundle, got, day)
    _log("%s: have %s; missing %s%s" % (bundle, sorted(got) or "nothing", gap or "nothing",
                                        "; nothing today: %s" % none_today if none_today else ""))
    carried = sorted(pid for pid, rec in got.items() if rec.get("from_base"))
    if carried:
        _log("%s: from the %s file: %s" % (bundle, b.get("base"), ", ".join(carried)))
    if gap and not final and not force and not extra:
        _log("%s: waiting for the missing part(s) -- next tick" % bundle)
        return 0
    if bundle == "morning" or b.get("boards"):
        try:
            boards = {pid: png for pid, png in board_pages(day, reshoot=reshoot_boards).items()
                      if pid not in (extra or {})}
        except Exception as e:  # noqa: BLE001 -- never the PDF
            _log("sales board pages failed (%s: %s) -- PDF without them" % (type(e).__name__, str(e)[:160]))
            boards = {}
        if boards:
            _log("%s: sales board pages: %s%s" % (bundle, ", ".join(boards),
                                                 " (last week's final)" if day.weekday() == 0 else ""))
            if day.weekday() == 0:
                boards = {pid: (png, MONDAY_TITLES.get(pid, "")) for pid, png in boards.items()}
            pp, _got = _assemble(bundle, day, extra={**boards, **(extra or {})})
    if not pp:
        _log("%s: nothing arrived today -- no PDF" % bundle)
        if send:
            ST.mark_sent(bundle, day, "empty")
        return 0
    note = " ".join((note or b.get("note") or "").replace("_", " ").split())   # config "note": the 1pm redo
    title = "%s — %s %d%s" % (b["label"], day.strftime("%B"), day.day, " (%s)" % note if note else "")
    out = ST.bundle_dir(bundle, day) / ("%s %s%s%s.pdf" % (b["label"], day.strftime("%-m-%-d"),
                                                            " " + note.split(",")[0] if note else "",
                                                            " " + tag if (extra or preview_tab) else ""))
    vs = variants(bundle, pp)
    built = []                                   # [(chats, pdf, pages)]
    for chats, pages, folder in vs:
        o = out.parent / folder / out.name if folder else out
        PDF.build(pages, o)
        built.append((chats, o, pages))
        _log("%s: built %s (%d page(s))%s" % (bundle, o.name, len(pages),
                                               " for %s" % ", ".join(chats) if folder else ""))
    out, pages = built[0][1], built[0][2]        # the fullest copy: the preview's
    if preview_tab:
        from automations.shared import preview_tab as PT
        PT.upload(out, log=_log)
        _log("%s: preview in this machine's own workbook, %r tab (texted nobody)" % (bundle, PT.TAB))
        return 0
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
    if len(built) == 1:
        tickets = [(C.kind(bundle), built[0][1], b["groups"])]
    else:                                        # one text kind per chat (config.GROUP_ONLY)
        tickets = [(C.group_kind(C.kind(bundle), g), o, [g]) for chats, o, _p in built for g in chats]
    specs = [({"kind": k, "title": title, "by_campaign": {C.TEXT_CAMPAIGN: [str(o)]}}, chats)
             for k, o, chats in tickets]
    dead = [s["kind"] for s, _c in specs if not tp.spec_has_routes(s)]
    if dead:
        _log("%s: no route for %s/%s -- not queued" % (bundle, C.TEXT_CAMPAIGN, ", ".join(dead)))
        return 1
    for spec, chats in specs:
        mp = tp.write_manifest(spec, bd_run.OUTPUT_DIR / day.isoformat(),
                               "%s-%s" % (spec["kind"], dt.datetime.now().strftime("%H%M")))
        tob.drop(mp, by="text_bundles", day=day.isoformat())
        _log("%s: queued %s for %s" % (bundle, mp.name, chats))
    ST.mark_sent(bundle, day, "%s%s" % (" / ".join("%d pages" % len(p) for _c, _o, p in built),
                                         " (missing: %s)" % ", ".join(gap) if gap else ""))
    return 0


def swap_page(bundle: str, part: str, day: dt.date) -> int:
    """--swap: the corrected picture the laptop session left in this machine's
    own workbook (shared.preview_tab) goes on a page that already arrived."""
    from automations.day_orchestrator import mini_control
    from automations.shared import preview_tab as PT
    if part not in [p[0] for p in C.BUNDLES[bundle]["parts"]]:
        _log("%s has no page %r -- nothing swapped" % (bundle, part))
        return 1
    if ST.is_sent(bundle, day):
        _log("%s: already sent today -- nothing swapped" % bundle)
        return 1
    name, data = PT.read(machine=mini_control._machine_profile())
    said = ST.swap_picture(bundle, part, day, data)
    _log("%s, from %s" % (said, name))
    return 1 if "nothing swapped" in said else 0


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
    ap.add_argument("--note", default="", metavar="WORDS",
                    help="words after the date on the message and in the file's name, for a second file the same "
                         "day ('SaraPlus, Tableau is down'; _ = space)")
    ap.add_argument("--preview-tab", action="store_true",
                    help="build the PDF with whatever arrived and put it in the control sheet's "
                         "'Claude Preview' tab for the laptop session (texts nobody)")
    ap.add_argument("--reshoot-boards", action="store_true",
                    help="with a preview: shoot the NDS Sales Board pages fresh instead of taking "
                         "this morning's pictures")
    ap.add_argument("--reopen", action="store_true",
                    help="today's bundle went out short: keep the late parts for one full "
                         "resend (--send --final) instead of texting each alone")
    ap.add_argument("--swap", default=None, metavar="PART",
                    help="put the picture waiting in this machine's 'Claude Preview' tab on that page, which "
                         "already arrived and has not gone yet (texts nobody; refused once the PDF went)")
    a = ap.parse_args(argv)
    if a.swap and (not a.bundle or a.send or a.due or a.reopen or a.dm or a.preview_tab or a.extra):
        ap.error("--swap takes --bundle only")
    if a.extra and (a.due or (a.send and not (a.dm or a.preview_tab))):
        ap.error("--with is for a preview: --preview-tab, --dm or a dry run")
    if a.preview_tab and (a.send or a.due or a.reopen):
        ap.error("--preview-tab is a preview: no --send, --due or --reopen with it")
    if a.reshoot_boards and not (a.preview_tab or a.dm):
        ap.error("--reshoot-boards is for a preview (--preview-tab or --dm)")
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
    if a.swap:
        return swap_page(a.bundle, a.swap, day)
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
    return send_bundle(a.bundle, day, final=a.final, send=a.send, force=a.force, dm=a.dm, extra=extra,
                       tag=a.tag, preview_tab=a.preview_tab, reshoot_boards=a.reshoot_boards, note=a.note)


if __name__ == "__main__":
    sys.exit(main())
