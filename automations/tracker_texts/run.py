"""Capture one Tableau Country Tracker and text it to its iMessage group(s).

RUNS ON LUCY 2. Two things force that (both proven in production):
  * the iMessage groups + the one-time "control Messages" grant live on Lucy 2;
  * Lucy 2 already reaches Tableau (att_order_log pulls crosstabs there daily via
    tableau_patchright), so re-capturing the board here needs no cross-machine
    file transfer of the mini's PNG.

Invoked BY THE POLLER (the identity that holds the Messages grant): the mini
queues `text_tracker <id>` onto Lucy 2's control tab the moment the board posts to
Slack, and the poller runs this as a subprocess, which inherits the grant — the
same inheritance run_b2b_dispositions relies on.

Usage
  # dry-run (DEFAULT): capture the board, resolve the groups, send NOTHING.
  python -m automations.tracker_texts.run --tracker b2b_att_country

  # live: capture + text to each routed group, then drop a per-day .sent marker.
  python -m automations.tracker_texts.run --tracker b2b_box --send

--send is the ONLY thing that texts anyone. Everything else resolves + reports.
Python 3.9-safe (Lucy 2's runtime).
"""
from __future__ import annotations

import argparse
import datetime as dt
import shutil
import sys
import time
from pathlib import Path
from typing import Optional

from automations.tracker_texts import config as cfg
from automations.tableau_screenshots import pages as pages_mod
from automations.b2b_dispositions import text_post as tp

try:
    from zoneinfo import ZoneInfo
    _CENTRAL = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _CENTRAL = None


def _today() -> dt.date:
    return (dt.datetime.now(_CENTRAL) if _CENTRAL else dt.datetime.now()).date()


def _sent_marker(tracker_id: str, day: dt.date) -> Path:
    """One marker per (tracker, day). The control queue retries, and a double text
    is a duplicate to ~20 leaders, not a harmless re-run — so a completed send is
    recorded and never repeated the same day."""
    return cfg.OUTPUT_DIR / day.isoformat() / f"{tracker_id}.sent"


# Carlos 2026-12-04: "in the morning pdf on the tracker no one is highlighted".
# This run used to re-capture the board itself, and only the copy Lucy 3 posts
# in the Country Trackers thread goes through the highlighter (his row yellow,
# the org blue). Lucy 3 queues `text_tracker nds` the moment that post lands,
# so the highlighted picture is already there: text THAT one, the same copy the
# NDS Metrics thread gets (nds_metrics.tracker_copy). A fresh capture is only
# the fallback, so a Slack hiccup never leaves the PDF without a tracker
# (11/28: "This morning report is missing the tracker").
HIGHLIGHTED_FROM_SLACK = ("nds",)
SLACK_COPY_TRIES = 4
SLACK_COPY_WAIT_S = 45


def _highlighted_copy(tracker_id: str, day: dt.date, out_dir: Path, *,
                      tries: int = SLACK_COPY_TRIES,
                      wait_s: float = SLACK_COPY_WAIT_S,
                      sleep=None) -> Optional[Path]:
    """Today's highlighted board from the Country Trackers thread, copied into
    this report's own dir, or None (not this tracker / not there yet)."""
    if tracker_id not in HIGHLIGHTED_FROM_SLACK:
        return None
    sleep = sleep or time.sleep
    from automations.nds_metrics import tracker_copy as TC
    for i in range(tries):
        try:
            got = TC.fetch(day, log=lambda m: print("  " + m, flush=True))
            dest = out_dir / ("%s_highlighted.png" % tracker_id)
            shutil.copyfile(got, dest)
            print("  using the highlighted copy from the Country Trackers thread",
                  flush=True)
            return dest
        except Exception as e:  # noqa: BLE001 -- not posted yet / Slack hiccup
            last = i == tries - 1
            print("  highlighted copy not ready (%s: %s)%s" % (
                type(e).__name__, str(e)[:160],
                " -- capturing the board instead (NOT highlighted)" if last
                else " -- retrying in %ds" % wait_s), flush=True)
            if not last:
                sleep(wait_s)
    return None


def _picture_from_tab(tracker_id: str, out_dir: Path, tab: str) -> Path:
    """The corrected board the laptop session left in THIS machine's own queue
    workbook (shared.preview_tab's format, in `tab`), saved next to today's
    captures. Raises when the tab holds no picture: a forced re-send must never
    fall back to some other picture."""
    from automations.day_orchestrator import mini_control
    from automations.shared import preview_tab as PT
    name, data = PT.read(tab=tab, machine=mini_control._machine_profile())
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        ext = ".png"
    elif data[:3] == b"\xff\xd8\xff":
        ext = ".jpg"
    else:
        raise ValueError("the %r tab does not hold a picture (%s)" % (tab, name))
    dest = out_dir / ("%s_updated%s" % (tracker_id, ext))
    dest.write_bytes(data)
    print("  using %s (%s bytes) from this machine's %r tab"
          % (name, "{:,}".format(len(data)), tab), flush=True)
    return dest


def _send(group: str, text: str, png: Path, day: dt.date, *,
          dry_run: bool, force: bool) -> dict:
    """One group's send. A FORCED re-send into a bundle that already went today
    is texted by itself through the bundle's late path.

    Why (Carlos 2026-12-30: "Tracker this morning sent out wasn't updated. Send
    out the updated one"): the 6:30 file took the tracker from Slack
    (text_bundles.fetch_tracker), and store.drop() then skips any later copy of
    that page as "already in today's PDF". That is right for the morning
    capture finally landing (the same picture), but it swallowed the corrected
    board: the run would exit 0 and nobody got it."""
    if force and not dry_run and str(group or "").startswith("BUNDLE:"):
        from automations.text_bundles import store
        bundle, part = store.parse_token(group)
        if store.is_sent(bundle, day):
            got = store.late_send(bundle, part, text, [Path(png)], day)
            return {"group": group, "bundle": True, "text": text,
                    "images": [str(png)], "dropped": got,
                    "ok": bool(got.get("queued"))}
    return tp.send_to_group(group, text, [png], dry_run=dry_run)


def send_tracker(tracker_id: str, *, day: Optional[dt.date] = None,
                 dry_run: bool = True, headless: bool = False,
                 force: bool = False, from_tab: Optional[str] = None) -> dict:
    """Capture one tracker board and text it to every group it's routed to.

    Returns a result dict; never raises for a routing/idempotency skip (those are
    normal outcomes), only for a genuine capture or send failure.

    `force` re-captures and re-texts a tracker that already has today's .sent
    marker. The marker exists to stop the control queue's RETRIES from double-
    texting ~20 leaders, and that stays the default. But a board whose Tableau
    extract had not refreshed when we photographed it goes out WRONG, and the
    only fix is to send the corrected board the same day (Carlos, 2026-09-15:
    Box's extract landed after the 08:00 fail-open floor, so the morning text
    carried the previous week). Without this flag a corrected re-send was
    impossible: the marker swallowed it and the run still exited 0, so the fix
    looked like it had worked. A forced text says "(updated)" after the date.

    `from_tab` (a tab name) texts the picture the laptop session left in that
    tab of this machine's own workbook instead of the Slack copy or a capture -- the
    corrected, highlighted board (tableau_screenshots --probe-highlight on
    Lucy 3 paints it without posting anything).
    """
    day = day or _today()
    spec = pages_mod.by_id(tracker_id)
    if spec is None:
        raise SystemExit(
            f"--tracker: no tableau tracker with id {tracker_id!r}. "
            f"Known: {[p['id'] for p in pages_mod.PAGES]}")

    groups = cfg.route_for(tracker_id)
    result = {"tracker": tracker_id, "title": spec.get("title"), "day": day.isoformat(),
              "groups": groups, "dry_run": dry_run, "sent": [], "errors": [],
              "ok": False}
    if not groups:
        result["ok"] = True
        result["skipped"] = "not routed for texting"
        return result

    marker = _sent_marker(tracker_id, day)
    if marker.exists() and not dry_run and not force:
        result["ok"] = True
        result["skipped"] = "already texted %s" % marker.read_text().strip()[:40]
        return result

    out_dir = cfg.OUTPUT_DIR / day.isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    png = _picture_from_tab(tracker_id, out_dir, from_tab) if from_tab else None
    if png is not None:
        result["source"] = "picture from this machine's %r tab" % from_tab
    else:
        png = _highlighted_copy(tracker_id, day, out_dir)
    if png is not None:
        result.setdefault("source", "highlighted copy from the Country Trackers thread")
    else:
        result["source"] = "fresh capture (NOT highlighted)"
        # A stray human Chrome on Lucy 2 breaks the patchright capture, exactly as it
        # does for the other browser reports — close it first (best-effort).
        try:
            from automations.day_orchestrator import chrome_guard
            chrome_guard.close_stray_chrome()
        except Exception:  # noqa: BLE001 — a guard must never sink the run
            pass

        # Capture the SAME board tableau_screenshots posts (same view, same crop), into
        # this report's own output dir so it can't collide with the mini's image cache.
        from automations.tableau_screenshots import capture as cap
        from automations.shared.tableau_patchright import tableau_session
        with tableau_session(headless=headless, allow_form_login=False,
                             verbose=True) as page:
            png = cap.capture_page(page, spec, out_dir, verbose=True)
    result["image"] = str(png)

    text = cfg.caption(spec, day) + (" (updated)" if force else "")
    result["text"] = text
    for group in groups:
        try:
            res = _send(group, text, png, day, dry_run=dry_run, force=force)
            res["group"] = group
            result["sent"].append(res)
        except Exception as e:  # noqa: BLE001 — one group's failure never blocks the rest
            result["errors"].append("%s: %s: %s" % (group, type(e).__name__,
                                                    str(e)[:200]))

    result["ok"] = not result["errors"]
    if result["ok"] and not dry_run:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(dt.datetime.now().isoformat(timespec="seconds"))
    return result


def _describe(res: dict) -> str:
    lines = []
    verb = "WOULD TEXT" if res.get("dry_run") else "TEXTED"
    if res.get("skipped"):
        return "  skipped %s (%s)" % (res.get("tracker"), res["skipped"])
    lines.append("  %s: %s" % (res.get("tracker"), res.get("text")))
    if res.get("image"):
        lines.append("    image : %s" % res["image"])
    if res.get("source"):
        lines.append("    source: %s" % res["source"])
    for s in res.get("sent", []):
        if "dropped" in s:      # a BUNDLE route: what the bundle did with it
            lines.append("    %s %s -> %s" % (verb, s.get("group"), s["dropped"]))
            continue
        lines.append("    %s %s  (chat %s, %s participants, name=%r)" % (
            verb, s.get("group"), s.get("chat_id"), s.get("participants"),
            s.get("resolved_name")))
    for e in res.get("errors", []):
        lines.append("    ERROR %s" % e)
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Text a Tableau Country Tracker to "
                                             "its iMessage group(s).")
    ap.add_argument("--tracker", required=True,
                    help="tableau_screenshots pages.py id (e.g. b2b_att_country, "
                         "b2b_box)")
    ap.add_argument("--send", action="store_true",
                    help="actually text the groups (default: dry-run — capture + "
                         "resolve groups, send nothing)")
    ap.add_argument("--dry-run", action="store_true",
                    help="capture + resolve groups, send NOTHING. This is already "
                         "the default; the flag exists so the poller (and a human) "
                         "can state it explicitly. --send wins if both are passed.")
    ap.add_argument("--headless", action="store_true",
                    help="run the capture browser headless")
    ap.add_argument("--day", default=None, help="YYYY-MM-DD (default: today Central)")
    ap.add_argument("--force", action="store_true",
                    help="re-text even though today's .sent marker says this "
                         "tracker already went out. For the day the board was "
                         "photographed off a stale Tableau extract and the "
                         "groups need the corrected one. Texts the group AGAIN "
                         "— only use it when the first text was WRONG.")
    ap.add_argument("--from-tab", nargs="?", const="Claude Preview", default=None,
                    metavar="TAB",
                    help="with --force: text the picture the laptop session left in "
                         "this tab of this machine's own workbook (shared.preview_tab "
                         "format; default 'Claude Preview'), and post it in the NDS "
                         "Metrics thread too")
    args = ap.parse_args(argv)
    if args.from_tab and not args.force:
        ap.error("--from-tab is for a corrected re-send: pair it with --force")

    day = dt.date.fromisoformat(args.day) if args.day else _today()
    dry = not args.send
    print("Tracker texts — %s — tracker=%s day=%s%s" % (
        "DRY-RUN (no texts)" if dry else "SEND", args.tracker, day.isoformat(),
        "  [FORCED re-send — today's marker overridden]" if args.force else ""),
        flush=True)
    try:
        res = send_tracker(args.tracker, day=day, dry_run=dry,
                           headless=args.headless, force=args.force,
                           from_tab=args.from_tab)
    except Exception as e:  # noqa: BLE001
        print("  FAILED: %s: %s" % (type(e).__name__, str(e)[:240]), flush=True)
        if not args.from_tab:
            _nds_thread_copy(args.tracker, day, dry)
        return 1
    print(_describe(res), flush=True)
    fixed = (Path(res["image"]) if args.from_tab and res.get("ok")
             and res.get("image") else None)
    _nds_thread_copy(args.tracker, day, dry, picture=fixed)
    return 0 if res.get("ok") else 1


def _nds_thread_copy(tracker_id: str, day: dt.date, dry: bool,
                     picture: Optional[Path] = None) -> None:
    """The NDS Tracker also goes in the NDS Metrics thread (Carlos 2026-11-27:
    "lets add in the NDS tracker to this post ... you can still post on the
    tracker thread as well"). This row is queued the moment the board posts in
    #alphalete-gp-sales, so it is the trigger for a tracker that lands after
    the ~7am thread opened. The copy is the highlighted picture from that
    thread, not this run's capture, and it is skipped if already there
    (nds_metrics.tracker_copy). It runs whether the text went out or not,
    and it never fails the text row.

    `picture` = a corrected board that was just texted (--force --from-tab):
    it goes in the thread too, marked "(updated)", even though the morning's
    copy is already there."""
    if tracker_id != "nds":
        return
    if dry:
        print("  NDS Metrics thread: dry-run, not copied", flush=True)
        return
    try:
        from automations.nds_metrics import tracker_copy
        if picture is not None:
            tracker_copy.USE_FILE = picture
            try:
                said = tracker_copy.copy_to_thread(day, force=True, note="(updated)")
            finally:
                tracker_copy.USE_FILE = None
            print("  NDS Metrics thread (updated copy): %s" % said, flush=True)
            return
        print("  NDS Metrics thread: %s" % tracker_copy.copy_to_thread(day),
              flush=True)
    except Exception as e:  # noqa: BLE001 -- the text is this row's job
        print("  NDS Metrics thread copy failed (text unaffected): %s: %s"
              % (type(e).__name__, str(e)[:200]), flush=True)


if __name__ == "__main__":
    sys.exit(main())
