"""Rep Knock Threads — GPS red-flag threads in #alphalete-sales-knocking-data.

Raf (Loom, 2026-10-14) asked for each rep's OwnerVille knocking data in a
thread, hourly, to catch knocks logged away from the door. Megan narrowed it
the same day:
  * ONLY reps whose GPS failures TODAY reach config.FLAG_FAIL_PCT (25%) are
    posted. The parent is the rep's name only; the chart goes in the thread.
  * A STREAK of days over the line puts that many 🚩 after the name.
  * The roster RESETS DAILY: the first tick of a new day deletes the previous
    day's posts (Lucy's own messages only) and starts a fresh list.
  * The chart: today on top, ongoing vitals (week so far, Mon–Sun) at the bottom.

Each tick (hourly, 10 AM–9 PM CT):
  1. Reset: clear any earlier day's threads still up.
  2. Pull Raf's office knocks (finished days cached; only today is re-pulled).
  3. Every rep over the line today gets a parent "Name 🚩🚩" the first time,
     then a fresh chart in that thread whenever their door count changed.
     New GPS failures get a 🚩 line on the reply.

DRY-RUN BY DEFAULT — renders to output/rep_knock_threads/preview/, posts and
deletes nothing. --send does both.

    python -m automations.rep_knock_threads.run                 # dry-run
    python -m automations.rep_knock_threads.run --rep "Shelja"  # dry-run, one rep
    python -m automations.rep_knock_threads.run --send          # live tick
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
from zoneinfo import ZoneInfo

from automations.rep_knock_threads import config as C
from automations.rep_knock_threads import pull as P
from automations.rep_knock_threads import render as R
from automations.rep_knock_threads import stats as S


def now_local() -> dt.datetime:
    return dt.datetime.now(ZoneInfo(C.TZ)).replace(tzinfo=None)


def in_window(t: dt.datetime) -> bool:
    return C.FIRST_HOUR <= t.hour <= C.LAST_HOUR


# ── state ────────────────────────────────────────────────────────────────
# {"days": {"2026-10-14": {"cleared": false, "reps": {rep_id: {...}}}},
#  "last_hour": "2026-10-14T15"}
def load_state() -> dict:
    try:
        st = json.loads(C.STATE_PATH.read_text())
    except Exception:
        st = {}
    st.setdefault("days", {})
    return st


def save_state(state: dict) -> None:
    C.STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = C.STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(C.STATE_PATH)


def day_state(state: dict, day: dt.date) -> dict:
    return state["days"].setdefault(day.isoformat(), {"cleared": False, "reps": {}})


# ── slack ────────────────────────────────────────────────────────────────
def parent_text(rep: str, streak: int) -> str:
    return f"*{rep}* {S.flags(streak)}".rstrip()


def reply_text(s: dict, as_of: dt.datetime, alert: str) -> str:
    t = s["today"]
    if s.get("carried"):
        line = (f"{R._hm(as_of)} update — on a {s['streak']}-day GPS streak coming "
                f"into today · {t['knocks']} door{'s' if t['knocks'] != 1 else ''} so far today")
        return f"{line}\n{alert}" if alert else line
    line = (f"{R._hm(as_of)} update — GPS failed on {t['gps_fail']} of "
            f"{t['knocks']} doors today ({R._pct(t['gps_fail_pct'])})")
    return f"{line}\n{alert}" if alert else line


def _client():
    from automations.shared.slack_metrics_post import _client as lucy
    return lucy()


def check_channel(client) -> None:
    info = client.conversations_info(channel=C.CHANNEL_ID)
    ch = info.get("channel") or {}
    if not ch.get("is_member", True):
        raise RuntimeError(f"Lucy is not a member of {C.CHANNEL_NAME} — "
                           "add her to the channel first")


def post_parent(client, text: str) -> str:
    r = client.chat_postMessage(channel=C.CHANNEL_ID, text=text,
                                unfurl_links=False, unfurl_media=False)
    if not r.get("ok") or not r.get("ts"):
        raise RuntimeError(f"parent post failed: {r.get('error')}")
    return r["ts"]


def post_card(client, thread_ts: str, pngs: list, comment: str) -> bool:
    """All of a rep's pages as ONE thread reply (Slack takes up to 10 files per
    message; more pages go in a follow-up). True only once every batch's first
    image is visible in the thread."""
    from automations.shared.slack_metrics_post import (
        _uploaded_file_id, wait_for_share)
    ok = True
    for i in range(0, len(pngs), 10):
        batch = pngs[i:i + 10]
        r = client.files_upload_v2(
            channel=C.CHANNEL_ID, thread_ts=thread_ts,
            file_uploads=[{"file": str(p), "filename": p.name} for p in batch],
            initial_comment=comment if i == 0 else None)
        if not r.get("ok"):
            return False
        # GREEN MEANS DELIVERED: an accepted upload is not a landed image.
        fid = _uploaded_file_id(r)
        ok = bool(wait_for_share(client, C.CHANNEL_ID, thread_ts, fid or "",
                                 text=comment if i == 0 else "")) and ok
    return ok


def clear_thread(client, thread_ts: str, my_uid: str, keep_parent: bool = False) -> bool:
    """Delete LUCY'S OWN messages in one thread (replies + their images, then
    the parent). Anyone else's reply is left alone. True when nothing of
    Lucy's is left."""
    try:
        msgs = client.conversations_replies(channel=C.CHANNEL_ID, ts=thread_ts,
                                            limit=200).get("messages") or []
    except Exception as e:
        if "thread_not_found" in str(e) or "message_not_found" in str(e):
            return True                       # already gone
        print(f"  ⚠ couldn't read thread {thread_ts}: {e}")
        return False
    ok = True
    # Replies first, parent last, so a half-finished clear never strands
    # Lucy's images under a deleted parent.
    for m in sorted(msgs, key=lambda m: m.get("ts") == thread_ts):
        if m.get("user") != my_uid:
            continue
        if keep_parent and m.get("ts") == thread_ts:
            continue
        try:
            for f in m.get("files") or []:
                if f.get("id"):
                    client.files_delete(file=f["id"])
            if m.get("ts") and not m.get("subtype") == "tombstone":
                try:
                    client.chat_delete(channel=C.CHANNEL_ID, ts=m["ts"])
                except Exception as e:
                    if "message_not_found" not in str(e):
                        raise
        except Exception as e:
            ok = False
            print(f"  ⚠ couldn't delete {m.get('ts')}: {e}")
        time.sleep(0.6)
    return ok


def reset_old_days(client, state: dict, today: dt.date, *, send: bool) -> None:
    """Daily reset: every earlier day's threads come down."""
    my_uid = client.auth_test()["user_id"] if send else ""
    for key in sorted(state["days"]):
        if key >= today.isoformat():
            continue
        ds = state["days"][key]
        if ds.get("cleared"):
            continue
        threads = [(r.get("rep", rid), r["thread_ts"])
                   for rid, r in ds.get("reps", {}).items() if r.get("thread_ts")]
        if not send:
            print(f"  [dry-run] reset: would delete {len(threads)} thread(s) from {key}")
            continue
        all_ok = True
        for rep, ts in threads:
            all_ok = clear_thread(client, ts, my_uid) and all_ok
        ds["cleared"] = all_ok
        save_state(state)
        print(f"[rep_knocks] reset {key}: {len(threads)} thread(s) "
              + ("deleted" if all_ok else "PARTLY deleted — retrying next tick"))
    # Forget cleared days older than a week.
    for key in [k for k, v in state["days"].items()
                if v.get("cleared") and k < (today - dt.timedelta(days=7)).isoformat()]:
        state["days"].pop(key, None)


# ── main ─────────────────────────────────────────────────────────────────
def _match(rep_filter: str, s: dict) -> bool:
    if not rep_filter:
        return True
    f = rep_filter.strip().lower()
    return f == s["rep_id"] or f in s["rep"].lower()


def _session_busy() -> str:
    """Who holds Lucy 3's one ownerville session, or "" when it is free."""
    try:
        from automations.shared.tableau_patchright import ownerville_session_holder
        return ownerville_session_holder()
    except Exception:  # noqa: BLE001 — can't tell → don't skip, let the pull wait
        return ""


def _can_wait_a_tick(state: dict, as_of: dt.datetime) -> bool:
    """A busy session (the evening knocks jobs hold it ~10-20 min) is not a
    failure while a later tick can still catch up: 10/23 logged three FAILED
    incidents (5:19, 6:16, 7:15 PM) that the next tick fixed every time.
    Stop skipping — wait and fail loud — once no hour has landed for 2+ hours,
    or on the 9 PM hour's last tick, when nothing comes after."""
    if as_of.hour == C.LAST_HOUR and as_of.minute >= 50:
        return False
    last = state.get("last_hour") or ""
    if not last.startswith(as_of.date().isoformat()):
        return as_of.hour <= C.FIRST_HOUR + 1     # nothing landed yet today
    try:
        landed = dt.datetime.strptime(last, "%Y-%m-%dT%H")
    except ValueError:
        return False
    return as_of.replace(minute=0, second=0, microsecond=0) - landed <= dt.timedelta(hours=2)


# What a slow or busy OwnerVille looks like. Anything else (rows from another
# office, a changed table) is a real problem and fails at once.
_SLOW_OV = re.compile(
    r"timeout|timed out|no rqst token|held the ownerville session|"
    r"session expired or missing|failed to fetch|net::err_|"
    r"knock report failed 3x", re.I)


def _wait_for_next_tick(state: dict, as_of: dt.datetime, err: Exception) -> bool:
    """One missed pull an hour-run can still catch up on is not a failure
    (December 2026: 15 red tickets, nearly all fixed by the next tick). The
    SECOND miss in a row is, and so is one with no tick left to catch it."""
    missed_today = (state.get("pull_missed") or "").startswith(
        as_of.date().isoformat())
    if missed_today or not _SLOW_OV.search(f"{type(err).__name__}: {err}"):
        return False
    # The pull itself can take 10+ minutes, so ask the clock again.
    now = now_local()
    if not in_window(now) or not _can_wait_a_tick(state, now):
        return False
    state["pull_missed"] = as_of.isoformat(timespec="minutes")
    return True


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--send", action="store_true",
                    help="post + do the daily reset (default: dry-run)")
    ap.add_argument("--rep", default="", help="only this rep (name piece or OwnerVille id)")
    ap.add_argument("--date", help="as-of day YYYY-MM-DD (dry-run only)")
    ap.add_argument("--force", action="store_true",
                    help="ignore the posting hours and re-post even if nothing changed")
    ap.add_argument("--tick", action="store_true",
                    help="LaunchAgent mode: post at most once per clock hour")
    ap.add_argument("--repost", action="store_true",
                    help="with --send: delete Lucy's chart replies in today's threads "
                         "(names stay) and post fresh charts in their place")
    ap.add_argument("--headless", action="store_true")
    a = ap.parse_args(argv)

    if a.date and a.send:
        print("[rep_knocks] --date is for previews only; it never posts or deletes")
        return 2
    as_of = now_local()
    today = dt.date.fromisoformat(a.date) if a.date else as_of.date()
    if a.date:
        as_of = dt.datetime.combine(today, dt.time(C.LAST_HOUR, 0))
    elif not a.force and not in_window(as_of):
        print(f"[rep_knocks] {as_of:%H:%M} CT is outside "
              f"{C.FIRST_HOUR}:00–{C.LAST_HOUR}:00 — nothing to do")
        return 0
    hour_key = f"{as_of:%Y-%m-%dT%H}"
    state = load_state()
    if a.tick and a.send and state.get("last_hour") == hour_key:
        return 0          # this hour already went out; the agent ticks every 10 min
    if a.tick and a.send:
        who = _session_busy()
        if who and _can_wait_a_tick(state, as_of):
            print(f"[rep_knocks] {as_of:%H:%M} CT: ownerville session busy ({who}) "
                  "— skipping this tick, the next one (10 min) retries")
            return 0
    mode = "SEND" if a.send else "DRY-RUN"
    print(f"[rep_knocks] {mode} as of {as_of:%Y-%m-%d %H:%M} CT → {C.CHANNEL_NAME}")

    if a.send:
        # START-OF-RUN SEED: a run that dies after this line (OwnervilleBusy,
        # 2026-10-14 21:01) must not leave an earlier hour's clean manifest
        # standing in for it. alert=False: the seed is not a failure.
        _manifest(failed=["run did not finish"], note="started", seed=True)

    client = _client() if a.send else None
    if client:
        check_channel(client)
    reset_old_days(client, state, today, send=a.send)

    week = [d for d in S.week_days(today) if d <= today]
    back = [today - dt.timedelta(days=i) for i in range(C.STREAK_LOOKBACK_DAYS)]
    days = sorted(set(week) | set(back))
    try:
        by_day = P.pull_days(days, today, headless=a.headless)
    except Exception as e:  # noqa: BLE001 — a slow OwnerVille gets one more tick
        if not (a.tick and a.send and _wait_for_next_tick(state, as_of, e)):
            raise
        save_state(state)
        print(f"[rep_knocks] {as_of:%H:%M} CT: OwnerVille didn't answer "
              f"({type(e).__name__}: {str(e)[:160]}) — nothing posted; the next "
              "tick (10 min) tries again, and a second miss is a failure")
        return 0
    state.pop("pull_missed", None)
    week_knocks = [r for d in week for r in by_day.get(d, [])]
    today_reps = {r["rep_id"] for r in by_day.get(today, [])}

    try:
        from automations.shared import terminated_icds as ti
        ti.alert_terminated(sorted({r["rep"] for r in by_day.get(today, [])}),
                            report_label=C.REPORT_NAME)
    except Exception as e:
        print(f"[rep_knocks] (terminated check skipped: {e})")

    ds = day_state(state, today)
    if a.repost and a.send:
        # Swap today's charts for a fresh render (e.g. a layout change):
        # Lucy's replies go, the name post stays, and the loop below re-posts.
        my_uid = client.auth_test()["user_id"]
        for rid, r in ds["reps"].items():
            if r.get("thread_ts"):
                ok = clear_thread(client, r["thread_ts"], my_uid, keep_parent=True)
                print(f"[rep_knocks] repost: cleared {r.get('rep', rid)}'s charts"
                      + ("" if ok else " (PARTLY)"))
                r.pop("posted_count", None)
                r.pop("seen_fail_ids", None)
        save_state(state)
    preview = C.OUT_DIR / "preview" / f"{today.isoformat()}_{as_of:%H%M}"
    posted = skipped = failed = 0
    failed_reps = []
    landed_reps = []
    over = []
    reps = S.group_by_rep(week_knocks)
    # Reps knocking today + reps carrying a streak in from the last few days.
    names = {r["rep_id"]: r["rep"] for d in days for r in by_day.get(d, [])}
    recent = {r["rep_id"] for back in range(1, C.CARRY_DAYS + 1)
              for r in by_day.get(today - dt.timedelta(days=back), [])}
    candidates = today_reps | recent
    for rep_id in sorted(candidates, key=lambda i: names.get(i, "").lower()):
        s = S.rep_week(reps.get(rep_id, []), today)
        s["rep"], s["rep_id"] = names.get(rep_id, s["rep"]), rep_id
        if not _match(a.rep, s):
            continue
        rs = ds["reps"].get(rep_id)
        s["streak"], carried = S.today_streak(rep_id, by_day, today)
        # Over the line today, OR carrying a 2+ day streak in, OR already up
        # today (a thread stays up and keeps updating for the rest of the day).
        if not (s["flagged"] or carried or (rs and rs.get("thread_ts"))):
            continue
        s["carried"] = carried
        over.append(f"{s['rep']} {R._pct(s['today']['gps_fail_pct'])} "
                    f"{S.flags(s['streak'])}{' (carried)' if carried else ''}".rstrip())
        rs = ds["reps"].setdefault(rep_id, {"rep": s["rep"]})
        if not a.force and rs.get("posted_count") == s["today"]["knocks"]:
            skipped += 1
            continue

        seen = set(rs.get("seen_fail_ids", []))
        fresh = S.new_failures(s["today_rows"], seen)
        alert = S.alert_line(fresh)
        pngs = R.render(s, as_of=as_of, out=preview / f"{_slug(s['rep'])}_{rep_id}.png")
        comment = reply_text(s, as_of, alert)

        if not a.send:
            print(f"  [dry-run] {parent_text(s['rep'], s['streak'])}  → {len(pngs)} page(s)\n"
                  f"            {comment.replace(chr(10), ' | ')}")
            posted += 1
            continue

        try:
            if not rs.get("thread_ts"):
                rs["thread_ts"] = post_parent(client, parent_text(s["rep"], s["streak"]))
                save_state(state)
            ok = post_card(client, rs["thread_ts"], pngs, comment)
        except Exception as e:
            ok = False
            print(f"  ✗ {s['rep']}: {e}")
        if ok:
            posted += 1
            rs["posted_count"] = s["today"]["knocks"]
            rs["seen_fail_ids"] = sorted(seen | {str(r["knock_id"]) for r in fresh})
            save_state(state)
            print(f"  ✓ {parent_text(s['rep'], s['streak'])}: {comment.splitlines()[0]}")
            landed_reps.append(s["rep"])
        else:
            failed += 1
            failed_reps.append(s["rep"])
            print(f"  ✗ {s['rep']}: chart did not land in the thread")
        time.sleep(C.UPLOAD_PAUSE_S)

    if a.send and a.tick and not failed:
        state["last_hour"] = hour_key
    if a.send:
        save_state(state)
    print(f"[rep_knocks] over {C.FLAG_FAIL_PCT:.0f}% GPS failed today: "
          + (", ".join(over) if over else "nobody"))
    tag = "DRY-RUN " if not a.send else ""
    print(f"[rep_knocks] {tag}posted={posted} skipped={skipped} failed={failed}")
    if not a.send and posted:
        print(f"[rep_knocks] previews: {preview}")
    if a.send:
        # THE DELIVERY RECORD delivery_check.may_close reads. `posted` only
        # counts cards post_card confirmed IN the thread, so ok=true here means
        # every card this hour owed landed (0 owed = nothing to deliver, also
        # true). Without it a clean run can only say "ran" — the 10/14 ticket.
        _manifest(failed=failed_reps, succeeded=landed_reps,
                  note=f"posted={posted} skipped={skipped} failed={failed}")
    return 1 if failed else 0


def _manifest(*, failed, succeeded=(), note="", seed=False) -> None:
    """Write today's run-manifest under this report's schedule id. Silent
    (alert=False) in both uses: the orchestrator's own FAILED post already
    speaks for a bad run, and a second ping per hour would be noise. Never
    raises — a manifest that cannot be written must not cost the posts."""
    try:
        from automations.shared.run_manifest import write_manifest
        write_manifest("rep_knock_threads", failed=list(failed),
                       succeeded=list(succeeded), kind="rep",
                       note=note, alert=False,
                       **({"ok": False} if seed else {}))
    except Exception as e:  # noqa: BLE001
        print(f"[rep_knocks] (manifest not written: {type(e).__name__}: {e})")


if __name__ == "__main__":
    sys.exit(main())
