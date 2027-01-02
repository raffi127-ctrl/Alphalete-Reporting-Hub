"""Program Sales Boards — daily Slack thread (VA-replacement Items 5-8).

RESTRUCTURED 2026-08-30 (Carlos): the standalone "Vantura Production" thread
is RETIRED. Each board's TWO images — (a) the weekly ranking and (b) the
Highrollers cut for yesterday, titled with YESTERDAY's date — now reply into
the thread where their audience already reads:

    :briefcase: B2B Sales Board  -> the day's B2B METRICS thread (this run
        creates it at 5:10 if the metrics runner hasn't yet — which is what
        makes the board the thread's FIRST screenshot), followed at 5:20 by
        the :moneybag: Revenue Board (vantura_revenue_board).
    :satellite_antenna: Verizon Sales Board -> the day's VERIZON METRICS
        thread ("*Verizon Metrics MM/DD/YYYY*" — Carlos 2026-10-08: "a Verizon
        metrics thread that gets posted every morning just like the B2B
        metrics thread"). Same 5:10 pass, same two rooms. This run is the ONLY
        thing that opens that parent; its day|channel -> ts record lives in
        output/sales_boards/verizon_thread_state.json, a sibling of (never
        the same file as) b2b_quality's thread_state.json.
    :package: BOX Sales Board    -> the day's BOX ORDER LOG thread (7:00) —
        posted by vantura_revenue_board's 7:25 pass (--program BOX here),
        after the 7:15 order-log confirm has corrected the cells.

Both in #alphalete-gp-sales AND #a-players-b2b; Zero Streaks ride the
A-Players B2B Metrics thread (NDS + BOX reps — the Verizon board is not part
of that callout; see ZEROS_PROGRAMS).

THREE BOARD TABS (2026-10-02): the reps live on per-campaign tabs with the
same geometry — "NDS Sales Board" (the AT&T program, called NDS on the sheet
since 2026-10-03; program key still B2B), "BOX Sales Board", "Verizon Sales
Board" (see automations/vantura_boards.py). Each program renders off ITS tab;
the week gate reads the gold cell on "NDS Sales Board" (the only place it is
typed — the other boards mirror it by formula).

Rendering lives in render.py — see its header for why we duplicate the tab and
hide rows per campaign instead of cropping ranges.

Reads the PROD sheet as of go-live (2026-07-18); set SALES_BOARD_SHEET_ID to the
sandbox id to build against a copy. DRY-RUN by default — posting needs --post.

Usage:
  python -m automations.sales_boards.run                  # dry-run: B2B + Verizon
  python -m automations.sales_boards.run --dry-run        # the same, spelled out
  python -m automations.sales_boards.run --program Verizon  # one program
  python -m automations.sales_boards.run --post           # post to the channel
  python -m automations.sales_boards.run --post --dm U…   # post to a DM (test)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path
from typing import Optional

from automations.recruiting_report.fill import open_by_key, _retry
from automations.pnl_office.run import _token
from automations.sales_boards import render as R
from automations.sales_boards import zeros as Z
from automations.vantura_boards import MAIN_TAB, board_on, board_ws, campaign_of, tab_for

SANDBOX_SHEET_ID = "15QzcyFqTzX9RYNJ2SvT_HOiyQsMU1v90wHjSUHA_cNc"   # re-copied 7/18
PROD_SHEET_ID = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"
# PROD by default as of go-live (Megan 2026-07-18). Set SALES_BOARD_SHEET_ID to
# the sandbox id to build against a copy again.
SHEET_ID = os.environ.get("SALES_BOARD_SHEET_ID", PROD_SHEET_ID)
# The main board ("NDS Sales Board"): the AT&T reps + the gold week cell. Each
# program renders off vantura_boards.tab_for(program) — B2B lands on the NDS
# tab, BOX on "BOX Sales Board".
TAB = MAIN_TAB
TEMP_TAB = "_sb_render_tmp"          # ephemeral copy we create + delete

# Boards that post to the thread. Sourced from render.PROGRAMS but with JE and
# Base dropped — JE: Megan 2026-07-22; Base: Carlos 2026-08-06 (no longer runs
# the base campaign, so ⚡ Base Sales Board should stop posting on both channels).
# (render.PROGRAMS stays full: it also drives rep-row detection in render.py.)
# "B2B" stopped 2026-10-21 (Carlos: "every thing that gets posted on the b2b
# metrics thread you can stop") — its board only ever went into that thread,
# which b2b_metrics no longer opens (offices.HELD_FROM_ALL).
PROGRAMS = [p for p in R.PROGRAMS if p not in ("JE", "Base", "B2B")]
# Verizon goes AFTER Lucy's 6am weather post (Carlos 2026-10-22). Before this,
# a pass that has only Verizon left has nothing to do yet.
VERIZON_NOT_BEFORE = dt.time(6, 10)
# The boards the Zero Streak images read (zeros.render_zeros stacks one block
# per tab). Verizon joined PROGRAMS on 2026-10-08 for its OWN thread; the
# Zero Streak callout stays what the A-Players B2B thread has always carried
# (NDS + BOX). Add "Verizon" here to stack its reps in as a third block.
# Zero Streaks rode the B2B Metrics thread — stopped with it (2026-10-21).
ZEROS_PROGRAMS: list = []
# The VA's per-program emoji, kept so the thread reads the way the channel is
# used to: ":briefcase: *B2B Sales Board 7.17*".
PROGRAM_EMOJI = {"B2B": ":briefcase:", "Base": ":zap:",
                 "JE": ":bulb:", "BOX": ":package:",
                 "Verizon": ":satellite_antenna:"}
OUT_DIR = Path(__file__).resolve().parents[2] / "output" / "sales_boards"
CHANNEL = ("#alphalete-gp-sales", "C07J46MQNUX")

# Carlos 7/23: the same Vantura Production thread also lands in his A-Players
# channel, and THAT copy carries the extra Zero Streak screenshots (they're a
# callout for his A-Players room, not for the main sales channel).
#   (name, channel_id, include_zeros?)
TARGETS = [
    ("#alphalete-gp-sales", "C07J46MQNUX", False),
    # A-PLAYERS STOPPED (Carlos 2026-10-28: "on the a players slack lets stop all of these")
    # — the boards and the Zero Streaks there are retired (the streaks
    # lived only in that room, so they stop entirely). The Box Revenue
    # Board imports this list too, so its A-Players leg stops with it.
]

# The second daily thread in the same channel — the three ATTTRACKER-B2B Tableau
# views. Those captures aren't built yet; the header lives here so both threads
# stay consistent when they land.
QUALITY_THREAD_TITLE = "B2B Quality & Bonus"
QUALITY_THREAD_ITEMS = ["Tiered Bonus", "Activation Rate", "Churn Rate"]


WE_CELL = (2, 2)        # B2 — the gold week-ending selector


def expected_we(yday):
    """(sunday_date, "M.D") the board's WE selector MUST show: the SUNDAY of
    YESTERDAY's week.

    Matters most on Monday — yesterday is Sunday, so we need the week that just
    COMPLETED, not the new one. Verified against her Monday 7/6 post, whose gold
    cell reads 7.5 (the completed week)."""
    sunday = yday + dt.timedelta(days=(6 - yday.weekday()) % 7)
    return sunday, f"{sunday.month}.{sunday.day}"


def we_matches(shown: str, want: str) -> bool:
    """Is the gold cell showing `want`, allowing for a LOST TRAILING ZERO?

    Picking a week from B2's dropdown stores it as a NUMBER, and a number cannot
    keep a trailing zero: week `8.30` comes back from the API as `8.3`. That is
    exactly how 2026-08-24 went wrong — the board had been rolled correctly, but
    the gate read '8.3', held, and the whole thing looked like a board nobody
    touched. (It also made the board's own date header render Jul 28–Aug 3: the
    AS3 anchor parsed "8.3" as month 8, day 3. AS3 now reads the real Sunday off
    WeekData!J:K instead, and B2 is kept as TEXT so the day-cell keys stay
    `<REP>|8.30` — the spelling `zeros.we_label` builds.)

    Comparing numerically as well as textually is safe because a WE is always a
    SUNDAY: within one year `x.3` and `x.30` are 27 days apart, never a multiple
    of 7, so they can never both be Sundays. Same for x.1/x.10 and x.2/x.20.
    """
    if shown == want:
        return True
    try:
        return float(shown) == float(want)
    except ValueError:
        return False


def check_we(grid, yday):
    """(ok, shown, want). We deliberately do NOT rewrite B2 ourselves: only some
    day cells are formulas keyed on it (=INDEX(WeekData…MATCH(REP|$B$2))) — the
    rest are hand-typed, so flipping the selector would repopulate a few cells
    and leave stale typed numbers behind, producing a mixed-week board. If the
    selector is on the wrong week we HOLD and say so."""
    r, c = WE_CELL
    shown = (grid[r - 1][c - 1] if len(grid) >= r and len(grid[r - 1]) >= c else "").strip()
    _, want = expected_we(yday)
    return we_matches(shown, want), shown, want


def header_title(day) -> str:
    """Parent's first line — also the needle used to find today's thread."""
    return f"Vantura Production {day.month:02d}/{day.day:02d}/{day.year}"


def header_text(day, zeros=None, tag: str = "") -> str:
    """Parent message. `zeros` (the render_zeros result) adds the Zero Streak line
    — only the A-Players copy gets it, so the two channels' parents differ by that
    one line while sharing the same title needle."""
    lines = [f"*{header_title(day)}*"]
    lines += [f"{PROGRAM_EMOJI.get(p, '')} {p} Sales Board".strip() for p in PROGRAMS]
    if zeros:
        lines.append(f"{Z.EMOJI} Zero Streak {tag}  "
                     f"({', '.join(Z.level_label(n) for n in sorted(zeros))})")
    return "\n".join(lines)


def quality_header_text(day) -> str:
    title = f"{QUALITY_THREAD_TITLE} {day.month:02d}/{day.day:02d}/{day.year}"
    return "\n".join([f"*{title}*"] + [f"• {i}" for i in QUALITY_THREAD_ITEMS])


def find_thread_ts(client, channel: str, day):
    """ts of today's parent, so a re-run never starts a second thread.

    Degrades to None (= start a fresh thread) if the history read fails. Lucy's
    token has channels:history + groups:history — enough for the real channel —
    but NOT im:history, so this raises in a --dm test run. A test shouldn't be
    able to crash the post path."""
    oldest = dt.datetime.combine(dt.date.today(), dt.time.min).timestamp()
    try:
        resp = client.conversations_history(channel=channel, oldest=str(oldest), limit=200)
    except Exception as e:  # noqa: BLE001
        print(f"    (thread lookup unavailable — {type(e).__name__}; starting a new thread)")
        return None
    needle = header_title(day)
    for msg in resp.get("messages", []):
        if needle in (msg.get("text") or ""):
            return msg.get("thread_ts") or msg.get("ts")
    return None


def _already_replied(client, channel: str, thread_ts: str, plain: str) -> bool:
    """Is this board's reply already in the thread?

    TWO signals, because either alone can miss:
      * the caption text — but Slack does NOT guarantee `initial_comment`
        survives as the file-share message's `text` in every upload path, and a
        false negative here re-posts duplicate images on the next pass;
      * the attached FILENAME — which we control ("<plain> (a).png").
    Both derive from `plain` (no emoji), since Slack may store the shortcode or
    the rendered character and a verbatim caption match would be unreliable.
    Also unescapes &/</> — Slack stores message text HTML-escaped.
    """
    try:
        rs = client.conversations_replies(channel=channel, ts=thread_ts, limit=200)
    except Exception:  # noqa: BLE001 — a lookup failure must not block posting
        return False
    for m in rs.get("messages", []):
        text = (m.get("text") or "").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
        if plain in text:
            return True
        if any((f.get("name") or "").startswith(plain) for f in (m.get("files") or [])):
            return True
    return False


def _publish_hub(status: str) -> None:
    """Flip the Hub card's pill. Best-effort — never fails the run. Called only
    on a real post (this fires 8x/day; publishing every pass would bury the
    activity log)."""
    try:
        from automations.day_orchestrator import hub_publish
        hub_publish.publish_done("sales_boards",
                                 "Sales Boards → #alphalete-gp-sales", status)
    except Exception:  # noqa: BLE001 — Hub publish must never break the post
        pass


# The schedule_config key — the first spelling delivery_check.manifest_ids tries.
REPORT_ID = "sales_boards"


def _is_real_target(dm_user: str = "") -> bool:
    """Only a post to the REAL rooms, off the PROD sheet, delivered anything."""
    return (not dm_user and SHEET_ID == PROD_SHEET_ID
            and not os.environ.get("SALES_BOARD_CHANNEL_ID"))


def _record_delivery(note: str, programs, *, real: bool,
                     run_ts: dt.datetime | None = None) -> None:
    """Write today's run manifest — the PROOF of delivery
    shared/delivery_check looks for.

    2026-09-14: the BOX pass held at 10:52 on a rolled board, the next pass
    posted, and the ticket still stayed open — "ran clean, but nothing can
    confirm it DELIVERED" — because this report has no verify and wrote no
    manifest. Written BEFORE _publish_hub, since that is where the close is
    decided.

    Only on a delivered exit 0: a dry run, a DM test, a scratch channel or the
    sandbox sheet delivered nothing; a hold (75) or crash already alerts, so it
    writes nothing either. Several passes a day share the one file — a later
    hold never overwrites an earlier pass's proof. Never raises."""
    if not real:
        return
    try:
        from automations.shared import run_manifest
        run_manifest.write_manifest(
            REPORT_ID, succeeded=[f"{p} Sales Board" for p in programs],
            note=note, run_ts=run_ts)
        print(f"  manifest: {note}")
    except Exception as e:                                      # noqa: BLE001
        print(f"  ⚠ couldn't write the run manifest ({type(e).__name__}: {e}) "
              f"— the boards are posted, but a failure ticket won't close itself")


def _replies(imgs: dict, zeros: dict, tag: str, want_zeros: bool,
             corrected: bool = False) -> list:
    """The thread's replies in post order: the boards, then (A-Players only) one
    reply per Zero Streak level. Each entry is
    (plain_needle, caption, [(local_path, slack_filename), …])."""
    out = []
    for p in PROGRAMS:
        parts = imgs.get(p) or {}
        if not parts:
            continue
        plain = f"{p} Sales Board {tag}"
        if corrected:
            # A re-post AFTER the order log corrected the board (the 5:10
            # thread already carries the original reply, and _already_replied
            # keys on the plain text — this suffix is what lets the corrected
            # images through, exactly once).
            plain += " (corrected)"
        out.append((plain, f"{PROGRAM_EMOJI.get(p, '')} *{plain}*".strip(),
                    [(parts[k], f"{plain} ({k}).png") for k in ("a", "b") if k in parts]))
        if "pct" in parts and not corrected:
            # Carlos 2026-10-24: the board tab's "% on the Board" block rides
            # along every morning (its own reply, so it dedupes on its own).
            pplain = f"{p} % On Board {tag}"
            out.append((pplain, f"\U0001F4CA *{pplain}*",
                        [(parts["pct"], f"{pplain}.png")]))
    if want_zeros:
        for n in sorted(zeros or {}):
            info = zeros[n]
            plain = Z.plain_caption(n, tag)
            caption = f"{Z.EMOJI} *{plain}*  —  {info['reps']} reps"
            out.append((plain, caption, [(info["path"], f"{plain}.png")]))
    return out


# ------------------------------------------------------------ thread routing
# RESTRUCTURE (Carlos 2026-08-30): the standalone "Vantura Production" thread
# is RETIRED. The B2B Sales Board images open (or join) the day's B2B METRICS
# thread — same parent b2b_metrics uses, coordinated through b2b_quality's
# thread_state.json so whoever posts first creates it and the metrics runner
# appends its sections after — and the BOX images go into the day's BOX ORDER
# LOG thread (box_order_log's 7:00 post; we reply by title). Both in the same
# two rooms as before: #alphalete-gp-sales + #a-players-b2b.

# LOOKING UP and OPENING the thread are two functions on purpose. This used to
# be one `metrics_thread_ts` that created the parent whenever this machine's
# thread_state.json had no entry — and that file lives only on the Lucy that
# posted. 2026-09-21 08:08 a laptop "checking" whether a board had landed
# called it, found no local state, and posted two empty
# "*B2B Metrics 09/21/2026*" parents (under Megan's name, in both channels)
# on top of Lucy's real 05:11 threads. A lookup can never post now, and the
# opener asks Slack before it trusts a missing state file.

def _b2b_header(today) -> str:
    from automations.b2b_metrics import offices as MO
    from automations.b2b_metrics import runner as MR
    # Parent is the bare title+date (Carlos 2026-09-13: no board lines under
    # the title — the first-reply contents list covers what's inside).
    return MR.header_text(MO.OFFICES["carlos"], today)


def _find_parent_ts(client, chan: str, today, header: str,
                    label: str) -> Optional[str]:
    """READ-ONLY: ts of today's parent in `chan` whose text starts with
    `header`, or None. Only top-level messages count (a reply quoting the
    title is not a parent), and the OLDEST hit wins — that is the real thread
    if a stray duplicate ever got posted after it. Never posts. Degrades to
    None when the history read fails (`label` names the thread in the log)."""
    header = header.strip()
    oldest = dt.datetime.combine(today, dt.time.min).timestamp()
    try:
        resp = client.conversations_history(channel=chan, oldest=str(oldest),
                                            limit=200)
    except Exception as e:  # noqa: BLE001
        print(f"    ({label} thread lookup unavailable in {chan} — "
              f"{type(e).__name__})")
        return None
    import html as _html
    hits = [m for m in resp.get("messages", [])
            if not m.get("thread_ts") or m.get("thread_ts") == m.get("ts")
            if _html.unescape(m.get("text") or "").strip().startswith(header)]
    if not hits:
        return None
    return min(hits, key=lambda m: float(m["ts"]))["ts"]


def find_b2b_metrics_thread_ts(client, chan: str, today) -> Optional[str]:
    """READ-ONLY: ts of the day's 'B2B Metrics' thread in `chan`, or None.
    Never posts, never writes thread_state.json — safe to call from anywhere.
    The state file answers first (no Slack scope needed); otherwise today's
    channel history, oldest matching parent wins (that is the real thread
    if a stray duplicate ever got posted after it)."""
    import automations.b2b_quality.run as bq
    ts = bq._load_state(today, chan).get("thread_ts")
    if ts:
        return ts
    return _find_parent_ts(client, chan, today, _b2b_header(today),
                           "b2b-metrics")


# ---- the Verizon Metrics thread (Carlos 2026-10-08) -------------------------
# Same shape as the B2B one, with ONE difference: nobody else posts into it.
# b2b_metrics / b2b_quality never see it, so it gets its OWN state file —
# a Verizon lookup or opener never reads, creates or rewrites b2b_quality's
# thread_state.json (which the metrics runner is also writing at this hour),
# and the B2B file's 10-key retention is not eaten by Verizon entries.
VERIZON_THREAD_TITLE = "Verizon Metrics"
VERIZON_STATE_FILE = OUT_DIR / "verizon_thread_state.json"


def verizon_header_title(day) -> str:
    """Parent's first line — the needle the lookup matches. Same spelling as
    b2b_metrics.runner.header_title: '<title> MM/DD/YYYY'."""
    return "{} {:02d}/{:02d}/{}".format(VERIZON_THREAD_TITLE, day.month,
                                        day.day, day.year)


def _verizon_header(today) -> str:
    """The parent message: the bare bold title+date, exactly the shape
    b2b_metrics.runner.header_text gives Carlos's (short_header) office —
    no board lines under the title."""
    return "*{}*".format(verizon_header_title(today))


def _load_verizon_state(day, channel: str) -> dict:
    """Today's {thread_ts, posted} for this channel, or {}. Mirrors
    b2b_quality.run._load_state on VERIZON_STATE_FILE; a missing or corrupt
    file reads as "no state", never as an error."""
    try:
        blob = json.loads(VERIZON_STATE_FILE.read_text())
    except Exception:  # noqa: BLE001 — missing/corrupt state must not block a post
        return {}
    entry = blob.get(f"{day.isoformat()}|{channel}")
    return entry if isinstance(entry, dict) else {}


def _save_verizon_state(day, channel: str, thread_ts: str, posted: list) -> None:
    """Best-effort persist — a state write failure never loses the post.
    Keeps the last ~10 day|channel keys, like the B2B file."""
    try:
        try:
            blob = json.loads(VERIZON_STATE_FILE.read_text())
        except Exception:  # noqa: BLE001
            blob = {}
        blob[f"{day.isoformat()}|{channel}"] = {"thread_ts": thread_ts,
                                                "posted": sorted(set(posted))}
        for k in sorted(blob)[:-10]:
            blob.pop(k, None)
        VERIZON_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        VERIZON_STATE_FILE.write_text(json.dumps(blob, indent=2))
    except Exception:  # noqa: BLE001
        pass


def find_verizon_metrics_thread_ts(client, chan: str, today) -> Optional[str]:
    """READ-ONLY: ts of the day's 'Verizon Metrics' thread in `chan`, or
    None. Never posts, never writes any state file — safe to call from
    anywhere (the 2026-09-21 double-parent rule applies here unchanged). Own
    state file first, then today's channel history, oldest parent wins."""
    ts = _load_verizon_state(today, chan).get("thread_ts")
    if ts:
        return ts
    return _find_parent_ts(client, chan, today, _verizon_header(today),
                           "verizon-metrics")


def open_verizon_metrics_thread(client, chan: str, today) -> str:
    """POSTS: the day's 'Verizon Metrics' thread in `chan`, creating the
    parent only when neither the state file nor Slack knows one. This is the
    only code that creates it. Only posting paths call this."""
    state = _load_verizon_state(today, chan)
    ts = find_verizon_metrics_thread_ts(client, chan, today)
    if not ts:
        ts = client.chat_postMessage(channel=chan,
                                     text=_verizon_header(today)).get("ts")
        print(f"    opened Verizon Metrics thread in {chan} ts={ts}")
        from automations.shared.slack_metrics_post import pin_message
        pin_message(client, chan, ts, log=print)
    if state.get("thread_ts") != ts:
        _save_verizon_state(today, chan, ts, list(state.get("posted") or []))
    return ts


def thread_kind(plain: str) -> str:
    """Which daily thread a reply belongs in, from its plain caption:
    'BOX Sales Board …' -> 'box' (BOX Order Log / Box Metrics thread),
    'Verizon Sales Board …' -> 'verizon', everything else (the B2B board and
    the Zero Streaks) -> 'b2b'."""
    if plain.startswith("BOX "):
        return "box"
    if plain.startswith("Verizon "):
        return "verizon"
    return "b2b"


def open_b2b_metrics_thread(client, chan: str, today) -> str:
    """POSTS: the day's 'B2B Metrics' thread in `chan`, creating the parent
    only if neither the state file nor Slack knows one (5:10 normally beats
    the metrics runner, which is exactly what puts the Sales Board FIRST in
    the thread — Carlos 2026-08-30). Only posting paths call this."""
    import automations.b2b_quality.run as bq
    state = bq._load_state(today, chan)
    ts = find_b2b_metrics_thread_ts(client, chan, today)
    if not ts:
        ts = client.chat_postMessage(channel=chan,
                                     text=_b2b_header(today)).get("ts")
        print(f"    opened B2B Metrics thread in {chan} ts={ts}")
    if state.get("thread_ts") != ts:
        bq._save_state(today, chan, ts, list(state.get("posted") or []))
    return ts


def box_thread_ts(client, chan: str, today):
    """ts of the day's 'Box Metrics — <Month D, YYYY>' thread in `chan`, or
    None — box_order_log posts it at 7:00 (8:30 fallback); we never create it.
    (Renamed from 'BOX Order Log' 2026-09-05, Carlos; the old title stays a
    fallback so a thread posted before the rename deploys is still found.)"""
    dates = (today.strftime("%B %d, %Y"),
             today.strftime("%B %d, %Y").replace(" 0", " "))
    needles = tuple("{} — {}".format(t, d)
                    for t in ("Box Metrics", "BOX Order Log") for d in dates)
    oldest = dt.datetime.combine(today, dt.time.min).timestamp()
    try:
        resp = client.conversations_history(channel=chan, oldest=str(oldest),
                                            limit=200)
    except Exception as e:  # noqa: BLE001
        print(f"    (box-thread lookup unavailable in {chan} — "
              f"{type(e).__name__})")
        return None
    import html as _html
    for m in resp.get("messages", []):
        text = _html.unescape(m.get("text") or "")
        if any(n in text for n in needles):
            return m.get("thread_ts") or m.get("ts")
    return None


def post_thread(imgs: dict, zeros: dict, day, yday, dry_run: bool,
                dm_user: str = "", corrected: bool = False) -> list:
    """Route each program's images into ITS thread (Carlos 2026-08-30):
    B2B -> the day's B2B Metrics thread (created here if absent, so the board
    is the thread's first screenshot); Verizon -> the day's Verizon Metrics
    thread (Carlos 2026-10-08; created here, and only here); BOX -> the day's
    BOX Order Log thread (never created here — box_order_log owns it;
    missing = hold). Zero Streaks ride the A-Players B2B Metrics thread,
    where their audience already is. dm_user still routes everything into
    one DM for a test."""
    tag = f"{yday.month}.{yday.day}"
    scratch = os.environ.get("SALES_BOARD_CHANNEL_ID")
    targets = ([(f"scratch ({scratch})", scratch, True)] if scratch
               else [t for t in TARGETS if t[1]])

    if dry_run:
        return [{"dry_run": True, "channel": name, "id": cid,
                 "header": "(joins B2B Metrics / Verizon Metrics / "
                           "BOX Order Log threads)",
                 "replies": [(cap, [f for _, f in ups])
                             for _, cap, ups in _replies(imgs, zeros, tag, wz,
                                                         corrected)]}
                for name, cid, wz in targets]

    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    if dm_user:      # a DM test gets the full set, zeros included
        targets = [(f"DM to {dm_user}",
                    client.conversations_open(users=dm_user)["channel"]["id"],
                    True)]

    out = []
    held = False
    for name, cid, wz in targets:
        ts_cache = {}

        def _ts_for(plain: str):
            if dm_user:
                return "dm"
            kind = thread_kind(plain)
            if kind not in ts_cache:
                if kind == "box":
                    ts_cache[kind] = box_thread_ts(client, cid, day)
                elif kind == "verizon":
                    # Verizon posts AFTER Lucy's 6am weather report (Carlos
                    # 2026-10-22) — before 6:10 this pass holds it and a
                    # later floor pass posts it.
                    if dt.datetime.now().time() < VERIZON_NOT_BEFORE:
                        ts_cache[kind] = None
                    else:
                        ts_cache[kind] = open_verizon_metrics_thread(
                            client, cid, day)
                else:
                    ts_cache[kind] = open_b2b_metrics_thread(client, cid, day)
            return ts_cache[kind]

        for plain, caption, ups in _replies(imgs, zeros, tag,
                                            wz and not corrected, corrected):
            ts = _ts_for(plain)
            if ts is None:
                out.append({"channel": name, "reply": plain,
                            "held": ("no BOX Order Log thread yet"
                                     if thread_kind(plain) == "box"
                                     else f"no {thread_kind(plain)} thread")})
                held = True
                continue
            if ts != "dm" and _already_replied(client, cid, ts, plain):
                out.append({"channel": name, "reply": plain,
                            "skipped": "already in thread"})
                continue
            r = client.files_upload_v2(
                channel=cid, thread_ts=None if ts == "dm" else ts,
                file_uploads=[{"file": str(p), "filename": f} for p, f in ups],
                initial_comment=caption)
            out.append({"channel": name, "reply": plain,
                        "images": len(ups), "ok": r.get("ok")})
            time.sleep(1)
    if held:
        out.append({"held": True})
    return out


def shown_sunday(shown: str, want_sunday):
    """The SUNDAY the gold cell is pointing at, or None if it can't be read.

    Only used to say WHICH WAY the board is off — forward (rolled early for
    today's fill) or backward (someone parked it on an old week). Handles the
    lost trailing zero the same way we_matches does: a WE is always a Sunday, so
    of `8.3` and `8.30` at most one can be, and that one is the answer.
    """
    try:
        m, d = (int(x) for x in str(shown).strip().split("."))
    except (ValueError, TypeError):
        return None
    # '1.3' on the board while 12.27 is wanted is NEXT year's Sunday.
    for year in (want_sunday.year, want_sunday.year + 1, want_sunday.year - 1):
        for day in (d, d * 10):
            try:
                cand = dt.date(year, m, day)
            except ValueError:
                continue
            if cand.weekday() == 6 and abs((cand - want_sunday).days) < 183:
                return cand
    return None


def roll_snapshot(want: str, on_sunday, out_dir: Path = OUT_DIR):
    """The board as week_roll found it right before rolling `want` forward, or
    None.

    week_roll writes output/sales_boards/week_roll_<from>_to_<to>_<date>.json on
    the machine that rolls (Lucy 2 — the same one that runs this report): every
    rep's seven day cells, 'Last Wk', and the campaign totals' 'Last Wk', exactly
    as displayed. That is the closing week's board, complete — which is what a
    pass that fires AFTER the roll still has to render.
    """
    from automations.sales_boards.zeros import we_label
    pattern = f"week_roll_{want}_to_{we_label(on_sunday)}_*.json"
    for path in sorted(out_dir.glob(pattern), reverse=True):
        try:
            snap = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if snap.get("from_week") == want and snap.get("reps"):
            snap["_path"] = str(path)
            return snap
    return None


def same_tab(a: str, b: str) -> bool:
    """Two board tab titles name the same board — equal, or the old and the
    new title of one board ("Sales Board" == "NDS Sales Board")."""
    if a == b:
        return True
    ca = campaign_of(str(a or ""))
    return bool(ca) and ca == campaign_of(str(b or ""))


def rewind_writes(grid, snap, tab: str = "") -> tuple:
    """(value writes, snapshot reps no longer on the board) that put the
    closing week back on a COPY of a rolled board.

    Columns are found by the header row's labels and rows by NAME, never by
    index. Scans everything from the header down to TOTAL, blank rows
    included: on 2026-09-14 a blank separator (row 11) made a stop-at-blank
    reader see 6 reps of 46, which would have rewound B2B and left every BOX
    rep on the new week.

    `tab` names the board the copy was duplicated from: the roll's snapshot
    carries every board's reps (each tagged with its tab), and only the ones
    from THIS tab belong on this copy — a rep from another board is neither
    written nor "missing". A snapshot from before the three-board split has
    no tags and is used whole; one from before the 2026-10-03 rename tags
    the old titles ("Sales Board" / "D2D Sales Board"), which still match
    the renamed tab (vantura_boards.campaign_of knows both spellings).

    Only rows the snapshot knows are written: a rep added after the roll keeps
    his INDEX formulas, which read blank for the old week — correct, he wasn't
    on that board."""
    from automations.sales_boards.week_roll import (DAYS, HDR_CAMPAIGN,
                                                    HDR_LAST, HDR_NAME, a1,
                                                    as_number)

    def cell(r, c):
        row = grid[r - 1] if len(grid) >= r else []
        return str(row[c - 1]).strip() if len(row) >= c else ""

    hdr_row = next((r for r in range(1, len(grid) + 1)
                    if HDR_NAME in [str(v).strip() for v in grid[r - 1]]), 0)
    if not hdr_row:
        raise SystemExit(f"no {HDR_NAME!r} header anywhere - is this the board?")
    hdr = {}
    for c, v in enumerate(grid[hdr_row - 1], 1):
        hdr.setdefault(str(v).strip().lower(), c)     # first one wins
    try:
        c_name, c_last = hdr[HDR_NAME.lower()], hdr[HDR_LAST.lower()]
        hdr[HDR_CAMPAIGN.lower()]
        c_days = [hdr[d.lower()] for d in DAYS]
    except KeyError as e:
        raise SystemExit(f"row {hdr_row} has no {e} column - the board's "
                         "headers changed.")

    by_name = {}
    for r in range(hdr_row + 1, len(grid) + 1):
        name = cell(r, c_name)
        if name.upper() in ("TOTAL", "LAST WEEK"):
            break            # the stats block below repeats campaign names
        if name:
            by_name.setdefault(name, r)

    def _mine(entry) -> bool:
        return not tab or not entry.get("tab") or same_tab(entry.get("tab"), tab)

    first, last, col_last = a1(c_days[0]), a1(c_days[-1]), a1(c_last)
    writes, missing = [], []
    for rep in snap.get("reps") or []:
        if not _mine(rep):
            continue
        row = by_name.get(rep.get("name"))
        if row is None:
            missing.append(rep.get("name"))
            continue
        days = (list(rep.get("days") or []) + [""] * 7)[:7]
        writes.append({"range": f"{first}{row}:{last}{row}",
                       "values": [[as_number(v) for v in days]]})
        writes.append({"range": f"{col_last}{row}",
                       "values": [[as_number(rep.get("last_wk", ""))]]})
    for info in (snap.get("campaigns") or {}).values():
        if not _mine(info):
            continue
        row = by_name.get(info.get("name"))
        if row is not None:
            writes.append({"range": f"{col_last}{row}",
                           "values": [[as_number(info.get("last_wk", ""))]]})
    return writes, missing


def _day_already_posted(day, yday, programs, corrected=False) -> bool:
    """Did an EARLIER pass already ship THIS PASS's replies in full?

    The week gate runs before anything is rendered, so a pass that fires AFTER a
    human rolls the board forward sees the "wrong" week and holds — even though
    the thread went out hours earlier on the right week. That is the normal
    Monday shape: the 5:00am fill closes out Sunday on week 8.23, we post, and
    then someone has to roll B2 to 8.30 before the 4:00pm fill (the roll-due
    reminder in #claudecorrections asks for it by name). On 2026-08-24 the 8:05
    pass held on that rolled board and opened an incident saying "today's thread
    was not posted" — three hours after it had been — whose fix line told the
    reader to set B2 back to 8.23, which would have broken the 4:00pm fill.

    A hold is only real if the day's boards are actually missing. True only when
    EVERY program's board reply is in the thread in EVERY target channel; any
    lookup failure returns False, since alerting twice beats swallowing a day
    that never posted.

    `programs` is THIS pass's program list, not the module's — the 2026-08-30
    restructure took BOX out of the 5:10 ladder (it rides vantura_revenue_board
    now), so a checker that kept demanding a BOX reply could never say "done"
    for a ladder pass. On 2026-09-07 that reopened the exact false alarm this
    function exists to prevent: the B2B board went out 05:10 in both rooms, a
    human rolled the board forward, and 07:15 held anyway and filed "today's
    thread was not posted" — whose fix line would have undone the roll. Same
    for `corrected`: that pass posts a differently-named reply, so it has to
    look for the name it will actually write.
    """
    targets = [t for t in TARGETS if t[1]]
    if os.environ.get("SALES_BOARD_CHANNEL_ID") or not targets:
        return False                      # a scratch-channel run proves nothing
    tag = f"{yday.month}.{yday.day}"
    suffix = " (corrected)" if corrected else ""
    try:
        from automations.shared import slack_metrics_post as smp
        import automations.b2b_quality.run as bq
        client = smp._client()
        for name, cid, _wz in targets:
            # Post-restructure the boards live in THREE threads: B2B in the
            # B2B Metrics thread (ts from the shared state file — never
            # create it from a checker), Verizon in the Verizon Metrics
            # thread (its own state file, same rule), BOX in the BOX Order
            # Log thread.
            for prog in [p for p in programs if p != "BOX"]:
                if prog == "Verizon":
                    ts = _load_verizon_state(day, cid).get("thread_ts")
                    if not ts:
                        print(f"    ({name}: no Verizon Metrics thread today)")
                        return False
                else:
                    ts = bq._load_state(day, cid).get("thread_ts")
                    if not ts:
                        print(f"    ({name}: no B2B Metrics thread today)")
                        return False
                plain = f"{prog} Sales Board {tag}{suffix}"
                if not _already_replied(client, cid, ts, plain):
                    print(f"    ({name}: {plain!r} is not in today's thread)")
                    return False
            if "BOX" in programs:
                ts = box_thread_ts(client, cid, day)
                plain = f"BOX Sales Board {tag}{suffix}"
                if not ts or not _already_replied(client, cid, ts, plain):
                    print(f"    ({name}: {plain!r} not posted yet)")
                    return False
    except Exception as e:  # noqa: BLE001 — unknown means "still might be missing"
        print(f"    (posted-check unavailable — {type(e).__name__}: {str(e)[:80]})")
        return False
    return True


def _alert_wrong_week(shown: str, want: str, yday, *, post: bool) -> None:
    """Say in #claudecorrections that we HELD, and name the cell that caused it.

    The hold below returns 75, and here that reaches nobody. Exit 75 only turns
    into an alert when the run came through `lucy rerun` or a Hub card; this
    report is driven by its OWN LaunchAgent (com.alphalete.sales-boards, 5:10am
    daily), so a hold is completely silent. On 2026-08-19 someone left the gold
    WE cell on an old week (8.9 while the board lived 8.23), this held at 5:10,
    and the missing production thread was only noticed three hours later — off a
    vantura-board-audit finding that happens to check the same cell. The board
    fix takes a minute once you know; the whole cost was not knowing.

    Best-effort and DRY-RUN AWARE: a human running `lucy rerun sales_boards`
    (no --post) to see where the board stands must not open a channel incident.

    Filed under the report's `standalone-` key so the one-thread-per-problem
    family rules apply, and so the next clean post closes it on its own
    (_publish_hub -> hub_publish -> resolve_report).
    """
    if not post:
        return
    # Which way is it off? A board sitting on a LATER week was rolled early for
    # the 4:00pm fill (the roll-due reminder asks for exactly that), so "set it
    # to 8.23" alone would leave the reader undoing the roll — and the fill
    # holding all afternoon. Say the whole round trip, or say nothing.
    sunday, _ = expected_we(yday)
    on = shown_sunday(shown, sunday)
    ahead = []
    if on and on > sunday:
        ahead = [f"Heads up: the board was rolled FORWARD to {shown} for "
                 f"today's fill — that roll is correct and has to stay. Set it "
                 f"to {want} only long enough for the next pass to post "
                 f"(≤25 min), then put it back on {shown} before the 4:00pm "
                 f"fill, or the fill holds all afternoon."]
    try:
        from automations.shared import incident_thread
        incident_thread.open_or_followup(
            key="standalone-sales_boards",
            title=f"Sales Boards held — the board is showing week {shown!r}, "
                  f"not {want!r}",
            channel_line=f"*Sales Boards* — gold WE cell reads {shown!r}, "
                         f"needs {want!r}; today's thread was not posted",
            body=[
                f"The Sales Board gold WE cell (tab {TAB!r}, row 2, right "
                f"of the 'WE' label) reads {shown!r}. {yday:%a %m/%d}'s numbers "
                f"live in week {want!r}, so posting now would ship the wrong "
                f"week — the run held instead and NOTHING was posted.",
                f"Fix: set that cell to {want}. Nothing else to re-run by hand; "
                "the next pass renders and posts, and closes this thread.",
                "Only some day cells are formulas keyed on that cell, so it is "
                "never rolled automatically — a human moves it to read an old "
                "week and forgets to move it back.",
                *ahead,
            ],
            label="Sales Boards → #alphalete-gp-sales",
        )
    except Exception:  # noqa: BLE001 — an alert must never change the hold
        pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--program", choices=PROGRAMS, help="just one program")
    ap.add_argument("--post", action="store_true",
                    help="ACTUALLY post to Slack (default dry-run)")
    ap.add_argument("--dry-run", action="store_true",
                    help="render only, post nothing — the default, spelled "
                         "out; wins over --post if both are given")
    ap.add_argument("--dm", metavar="USER_ID",
                    help="post the thread to a DM instead of the channel (test run)")
    ap.add_argument("--only-zeros", action="store_true",
                    help="render just the Zero Streak images (skip the boards)")
    ap.add_argument("--corrected", action="store_true",
                    help="re-post pass after an order-log correction: captions "
                         "carry '(corrected)' (so the morning reply doesn't "
                         "dedupe them away) and Zero Streaks are skipped")
    args = ap.parse_args(argv)
    if args.dry_run:
        args.post = False

    today = dt.date.today()
    yday = today - dt.timedelta(days=1)
    # The 5:10 run posts B2B and Verizon (each into its own Metrics thread):
    # the BOX images move to the BOX Order Log thread, which doesn't exist
    # until box_order_log's 7:00 post — the vantura_revenue_board 7:25 pass
    # posts them (with corrected data, since the 7:15 order-log confirm has
    # run by then). --program BOX still works for that pass and for the
    # corrected re-post.
    programs = [args.program] if args.program else \
        [p for p in PROGRAMS if p != "BOX"]
    off = [p for p in programs if not board_on(p)]
    if off:
        print(f"{', '.join(off)} board switched off "
              "(vantura_boards.OFF_BOARDS) — not posted")
        programs = [p for p in programs if board_on(p)]
        if not programs:
            return 0

    # 2026-12-09: with B2B and BOX off, Verizon is the only board left, and it
    # waits for 6:10 on purpose. The 5:10/5:35/6:00 passes used to run anyway,
    # hold it, and close the Hub card as "partial" — which opened a "ran
    # partial on Lucy 2" ticket in #claudecorrections every single morning
    # while the 6:25 pass posted fine. An expected wait is not a failure: leave
    # quietly, before the Hub pill opens, and let the 6:25 pass do the post.
    if (args.post and not args.dm and programs == ["Verizon"]
            and dt.datetime.now().time() < VERIZON_NOT_BEFORE):
        print(f"too early for Verizon (posts after "
              f"{VERIZON_NOT_BEFORE:%H:%M}) — nothing to do this pass")
        return 0

    sh = open_by_key(SHEET_ID)
    # One tab per program (vantura_boards): B2B off "NDS Sales Board", BOX
    # off "BOX Sales Board", Verizon off "Verizon Sales Board". The gold week
    # cell is on the main tab only.
    # board_ws falls back to a tab's pre-rename title, so a board that is
    # not renamed yet still renders.
    tabs = {p: tab_for(p) for p in programs}
    main_ws = board_ws(sh, TAB)
    print(f"sheet: {SHEET_ID[:12]}… "
          f"({'SANDBOX' if SHEET_ID == SANDBOX_SHEET_ID else 'PROD'})  "
          + "  ".join(f"{p}={t!r}" for p, t in tabs.items()))

    # GATE: the board must be showing the week that contains YESTERDAY before we
    # render anything (on Monday that's last week's completed week).
    ok, shown, want = check_we(_retry(main_ws.get, "A1:C3"), yday)
    sunday, _ = expected_we(yday)
    print(f"week check: board WE={shown!r}, need {want!r} "
          f"(week ending {sunday:%a %m/%d} — covers {yday:%a %m/%d})")
    snap = None            # set only when rendering a rolled-forward board
    if not ok:
        # A rolled-forward board is only a problem while the day is unposted —
        # see _day_already_posted. Checked before the hold so a late pass neither
        # alerts nor returns 75 (which the LaunchAgent ladder would keep retrying).
        if args.post and not args.dm and _day_already_posted(
                today, yday, programs, args.corrected):
            print(f"WRONG WEEK for a re-run (board reads {shown!r}, "
                  f"{yday:%a %m/%d} lives in {want!r}) — but this pass's "
                  f"replies ({', '.join(programs)}) are already in today's "
                  "thread, so there is nothing left to render. The board has "
                  "moved on to the week the 4:00pm fill needs; that is "
                  "correct, not a failure.")
            _record_delivery(f"{', '.join(programs)} already in today's thread",
                             programs, real=_is_real_target())
            return 0
        # Rolled FORWARD and this pass's boards are still missing: the Monday
        # BOX pass. The week roll moved to 08:20 on 2026-09-14, but the BOX
        # board only renders once the Box Metrics thread and csv exist (08:50 /
        # 09:40 rungs) — so every Monday it met a rolled board, held, and filed
        # an incident whose fix was to flip the live gold cell back and forth.
        # The roll's own snapshot IS the closing week's board: render it on the
        # temp copy and leave the live board where the 4:00pm fill needs it.
        on = shown_sunday(shown, sunday)
        if on and on > sunday and not args.only_zeros:
            snap = roll_snapshot(want, on)
        if snap is None:
            print(f"WRONG WEEK — holding. The gold WE cell reads {shown!r} but "
                  f"{yday:%a %m/%d}'s data lives in week {want!r}. Set B2 to "
                  f"{want} (or wait for the roll) and re-run; posting now would "
                  "ship the wrong week.")
            _alert_wrong_week(shown, want, yday, post=args.post and not args.dm)
            return 75      # EX_TEMPFAIL — the scheduler retries
        print(f"ROLLED FORWARD — the board reads {shown!r}; rendering week "
              f"{want!r} from the roll snapshot ({snap['_path']}) on the temp "
              "copy. The live board is not touched.")

    # Open a live 'running' pill so the card PULSES while the boards render/post;
    # _publish_hub below closes this same row into green/red. Gate MUST match the
    # close (`not args.dm`) — a --post --dm DM-test never calls _publish_hub, so
    # opening a row there would leave a stale pill that never closes (Megan 2026-07-29).
    if args.post and not args.dm:
        try:
            from automations.day_orchestrator import hub_publish
            hub_publish.publish_running("sales_boards",
                                        "Sales Boards → #alphalete-gp-sales")
        except Exception:  # noqa: BLE001 — Hub publish must never break the post
            pass

    for w in sh.worksheets():                 # clear any orphan from a crashed run
        if w.title == TEMP_TAB:
            sh.del_worksheet(w)
    # Zeros render on their OWN throwaway tabs — they overwrite the day columns
    # with a cross-week window, which would corrupt the boards if the two shared
    # a copy. They read the ZEROS_PROGRAMS boards (NDS + BOX), whichever
    # program this pass renders, so the one grouped-by-campaign image per
    # level (Carlos 7/23) survives the split; a later pass dedupes on the
    # caption. (Not on a rolled board: zeros read the live gold cell, which
    # has moved on. The 5:10 pass posts them before the roll anyway.)
    zrs = {} if (args.corrected or snap or not ZEROS_PROGRAMS) else \
        Z.render_zeros(sh, [board_ws(sh, t)
                            for t in dict.fromkeys(tab_for(p)
                                                   for p in ZEROS_PROGRAMS)],
                       SHEET_ID, _token(), yday, OUT_DIR)

    imgs = {p: {} for p in programs}
    if not args.only_zeros:
        # One temp copy per board tab, rendering the programs that live on it.
        by_tab = {}
        for p in programs:
            by_tab.setdefault(tabs[p], []).append(p)
        for tab, progs in by_tab.items():
            src = board_ws(sh, tab)
            tmp = sh.duplicate_sheet(src.id, new_sheet_name=TEMP_TAB)
            try:
                sh.batch_update({"requests": [{"clearBasicFilter": {"sheetId": tmp.id}}]})
                if snap:
                    writes, gone = rewind_writes(_retry(tmp.get_all_values),
                                                 snap, tab=tab)
                    _retry(tmp.batch_update, writes, value_input_option="USER_ENTERED")
                    # RAW, so 9.20 stays "9.20" for the title and the formulas' keys.
                    _retry(tmp.update, values=[[want]], range_name="B2",
                           value_input_option="RAW")
                    print(f"temp copy of {tab!r} rewound to {want}: {len(writes)} "
                          "range(s)"
                          + (f"; not on the board any more: {', '.join(gone)}"
                             if gone else ""))
                imgs.update(R.render_all(sh, tmp, SHEET_ID, _token(), yday,
                                         OUT_DIR, progs))
            finally:
                sh.del_worksheet(tmp)
                print(f"temp tab removed ({tab})")

    # Verizon's "% on the Board" block (Carlos 2026-10-24) — straight off the
    # live tab, after the boards render. Best-effort: a failed block never
    # holds the boards back. Skipped on --corrected (the block doesn't change
    # with an order-log correction) and on a rewound snapshot.
    if "Verizon" in imgs and imgs["Verizon"] and not args.corrected and not snap:
        try:
            from automations.sales_boards.pct_block import render_pct_block
            imgs["Verizon"]["pct"] = render_pct_block(
                tab_for("Verizon"), OUT_DIR / "Verizon % On Board.png")
        except Exception as e:  # noqa: BLE001
            print(f"  ! Verizon % On Board block failed: {e}")
    made = sum(len(v) for v in imgs.values()) + len(zrs)
    if not args.post:
        print(f"dry-run: {made} image(s) in {OUT_DIR}. Not posting.")
        for r in post_thread(imgs, zrs, today, yday, dry_run=True):
            print(f"WOULD post to {r['channel']} ({r['id']}) as a thread:")
            for line in r["header"].split("\n"):
                print(f"    {line}")
            for cap, names in r["replies"]:
                print(f"    ↳ {cap}  ({len(names)} image(s): {', '.join(names)})")
        return 0
    print("POSTING thread to Slack as Lucy:")
    try:
        results = post_thread(imgs, zrs, today, yday, dry_run=False,
                              dm_user=args.dm or "", corrected=args.corrected)
    except Exception:
        if not args.dm:              # a DM test shouldn't touch the Hub card either
            _publish_hub("failed")   # way — a failed test used to mark the card red
        raise
    for r in results:
        print(f"    {r}")
    held = any(r.get("held") for r in results if isinstance(r, dict))
    rejected = any(r.get("ok") is False for r in results if isinstance(r, dict))
    if not held and not rejected:
        _record_delivery(f"{', '.join(programs)} posted"
                         + (" (corrected)" if args.corrected else ""),
                         programs, real=_is_real_target(args.dm or ""))
    if not args.dm:                  # a DM test shouldn't touch the Hub card
        _publish_hub("partial" if held else "success")
    return 75 if held else 0


if __name__ == "__main__":
    sys.exit(main())
