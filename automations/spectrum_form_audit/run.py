"""Spectrum web-form audit — Sales Board vs the 'Spectrum Sales' form.

Raf 2026-11-28: every Spectrum internet sale on the Sales Board needs a web form. Each
run re-checks the WHOLE current week (Monday → yesterday), because Raf fills
the board by hand at night and sometimes adds a sale late — a gap that opens
or closes on any day of the week shows up on the next run. Starts Mon 11/30
(Raf checked the week of 11/23 by hand).

Two posts a day, one thread per day in #alphalete-sales:
  morning  who's missing forms (tags the rep) + forms the board doesn't show
  --night  the follow-up: still missing, or "we're good"
Raf + Twaddle are tagged on every reply.

Usage:
  python -m automations.spectrum_form_audit.run                 # DRY RUN (prints)
  python -m automations.spectrum_form_audit.run --to-eve        # preview to Eve's self-DM
  python -m automations.spectrum_form_audit.run --post          # live, morning
  python -m automations.spectrum_form_audit.run --post --night  # live, night
  --as-of 2026-12-02   pretend today is that date (checks through the day before)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:                                          # noqa: BLE001
    pass

from automations.spectrum_form_audit import audit as A

REPORT_ID = "spectrum_form_audit"
SHEET_ID = "1MC9pfKryQrRtcMthUBL2hOciDCaa83U059pz0N2CmHc"  # Alphalete SALES BOARD 2025
FORM_TAB = "Spectrum Sales"
FORM_URL = ("https://docs.google.com/forms/d/e/1FAIpQLSc9xW5iVEVYp5ZtoKQny1o4"
            "D3ERnqB8S5zkvYDhGJYudj9F8Q/viewform")
START = dt.date(2026, 11, 30)          # Raf: "start this Monday and forward"
CHANNEL = "C068PH3RFSM"                # #alphalete-sales (where the wrap-ups go)
EVE_SELF_DM = "D087ZGE2B0F"            # previews only
TITLE = ":memo: Spectrum Web Form Audit"
WATCHERS = ["U045Z8N0ZQC",             # Rafael Hidalgo
            "U048V0YA5FC"]             # Dylan Twaddle
TZ = "America/Chicago"

REPO = Path(__file__).resolve().parents[2]
STATE_PATH = REPO / "output" / "spectrum_form_audit" / "state.json"


def _today_ct() -> dt.date:
    from zoneinfo import ZoneInfo
    return dt.datetime.now(ZoneInfo(TZ)).date()


def window(today: dt.date) -> List[dt.date]:
    """Monday of yesterday's week → yesterday, never before START."""
    last = today - dt.timedelta(days=1)
    first = max(last - dt.timedelta(days=last.weekday()), START)
    n = (last - first).days + 1
    return [first + dt.timedelta(days=i) for i in range(max(n, 0))]


def _state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:                                      # noqa: BLE001
        return {}


def _save_state(blob: dict) -> None:
    for k in sorted(blob)[:-30]:
        blob.pop(k, None)
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(blob, indent=2), encoding="utf-8")


def load(days: List[dt.date], log=print):
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.alphalete_sales_board import tab_names
    week_ending = days[0] + dt.timedelta(days=6 - days[0].weekday())
    sh = open_by_key(SHEET_ID)
    titles = [w.title for w in _retry(sh.worksheets)]
    want = "Sales Board WE %d.%d" % (week_ending.month, week_ending.day)
    tab = tab_names.find(titles, want)
    if not tab:
        raise RuntimeError("no '%s' tab on the Sales Board yet" % want)
    res = _retry(sh.values_batch_get,
                 ["'%s'!A1:EZ200" % tab, "'%s'!A1:Z2000" % FORM_TAB])
    vr = res["valueRanges"]
    board = A.read_board(vr[0].get("values", []), week_ending)
    form = A.read_form(vr[1].get("values", []))
    log("board: '%s' — %d Spectrum reps · form: %d rows"
        % (tab, len(board.apps), len(form)))
    return board, form


def _slack_ids(names: List[str], log=print) -> Dict[str, str]:
    """Clean board name -> Slack id. Known-users store first, then an EXACT
    name match on the workspace (no substring guessing: a wrong tag is worse
    than a bold name)."""
    from automations.shared import slack_tag_learning as stl
    out: Dict[str, str] = {}
    todo = []
    for n in names:
        sid = stl.lookup(n)
        if sid:
            out[n] = sid
        else:
            todo.append(n)
    if not todo:
        return out
    try:
        from automations.shared import slack_metrics_post as smp
        client = smp._client()
        members, cursor = [], None
        while True:
            r = client.users_list(limit=200, cursor=cursor)
            members.extend(r.get("members", []))
            cursor = (r.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break
        index: Dict[str, set] = {}
        for u in members:
            if u.get("deleted") or u.get("is_bot"):
                continue
            p = u.get("profile", {})
            for nm in (u.get("real_name"), p.get("real_name"),
                       p.get("display_name")):
                if nm:
                    index.setdefault(A.norm(nm), set()).add(u["id"])
        for n in todo:
            ids = index.get(A.norm(n), set())
            if len(ids) == 1:
                out[n] = next(iter(ids))
    except Exception as e:                                 # noqa: BLE001
        log("  (slack name lookup failed: %s: %s)" % (type(e).__name__, str(e)[:120]))
    missing = [n for n in names if n not in out]
    if missing:
        log("  no Slack id (shown bold, not tagged): %s" % ", ".join(missing))
    return out


def _manifest(failed: List[str], *, dry_run: bool, note: str = "") -> None:
    try:
        from automations.shared import run_manifest as _rm
        _rm.write_manifest(REPORT_ID, failed=failed, kind="part", note=note,
                           dry_run=dry_run)
    except Exception as e:                                 # noqa: BLE001
        print("  (manifest not written: %s: %s)" % (type(e).__name__, str(e)[:120]))


def run(today: Optional[dt.date] = None, *, night: bool = False,
        mode: str = "dry", log=print) -> int:
    today = today or _today_ct()
    days = window(today)
    dry = mode == "dry"
    log("Spectrum form audit — %s run %s, checking %s"
        % ("night" if night else "morning", today,
           ", ".join(map(str, days)) or "nothing (starts %s)" % START))
    if not days:
        return 0
    try:
        board, form = load(days, log=log)
    except Exception as e:                                 # noqa: BLE001
        log("✗ reading the Sales Board: %s: %s" % (type(e).__name__, e))
        _manifest(["sales board read"], dry_run=dry, note=str(e)[:160])
        return 1

    res = A.compare(board, form, days)
    rep_names = sorted({A.clean_name(g.rep) for g in res.missing})
    tags = _slack_ids(rep_names, log=log) if rep_names else {}

    state = _state()
    day_state = state.setdefault(today.isoformat(), {})
    fixed = []
    if night:
        fixed = [n for n in day_state.get("morning_missing", [])
                 if n not in rep_names]
    text = A.render(res, tags=tags, watchers=WATCHERS, form_url=FORM_URL,
                    night=night, fixed_since_morning=fixed)

    if dry:
        log("\n[dry-run] would post in #alphalete-sales, thread '%s — %s':\n\n%s"
            % (TITLE, today, text))
        return 0

    from automations.shared import slack_metrics_post as smp
    try:
        if mode == "eve":
            client = smp._client()
            head = "*%s — preview %s*" % (TITLE, today)
            client.chat_postMessage(channel=EVE_SELF_DM,
                                    text=head + "\n\n" + text)
            log("preview sent to Eve's self-DM")
            return 0
        # Find today's thread by its title every time, never from state.json:
        # if someone deletes the title post, a saved ts makes the reply land
        # loose in the channel (12/15). No title found -> a new one is posted.
        head = smp.ensure_named_thread(TITLE, today, channel_id=CHANNEL)
        ts = head.get("thread_ts")
        if not ts:
            raise RuntimeError("no thread_ts: %s" % head)
        out = smp.post_reply_text_only(text, thread_ts=ts, channel_id=CHANNEL)
        log("posted (reply ts=%s)" % out.get("ts"))
        day_state["thread_ts"] = ts
        day_state["night_posted" if night else "morning_posted"] = True
        if not night:
            day_state["morning_missing"] = rep_names
        _save_state(state)
        _manifest([], dry_run=False)
        return 0
    except Exception as e:                                 # noqa: BLE001
        log("✗ post failed: %s: %s" % (type(e).__name__, str(e)[:200]))
        _manifest(["slack post"], dry_run=False, note=str(e)[:160])
        return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--night", action="store_true",
                    help="the night follow-up (still missing / all good)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--post", action="store_true", help="post to #alphalete-sales")
    g.add_argument("--to-eve", action="store_true", help="preview to Eve's self-DM")
    ap.add_argument("--as-of", help="YYYY-MM-DD: run as if today were this date")
    a = ap.parse_args(argv)
    today = dt.date.fromisoformat(a.as_of) if a.as_of else None
    mode = "post" if a.post else ("eve" if a.to_eve else "dry")
    return run(today, night=a.night, mode=mode)


if __name__ == "__main__":
    sys.exit(main())
