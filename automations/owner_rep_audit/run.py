"""Monthly owner rep audit — run it every day; it does what the day needs.

    python -m automations.owner_rep_audit.run                      # dry run
    python -m automations.owner_rep_audit.run --test-to U088E2KJEV8 --live
    python -m automations.owner_rep_audit.run --live               # for real
    python -m automations.owner_rep_audit.run --show               # state

Each run, in order (state in output/owner_rep_audit/<YYYY-MM>.json):
  1. START   first run on/after day SEND_DAY with no state for the month: read
             every granted office's active reps, DM each owner their list,
             open the month's thread in #l10-alphalete.
  2. POLL    read new DM replies and act (numbers -> confirm prompt,
             REMOVE -> deactivate in Slack, none -> done, else -> ask again).
  3. REMIND  once, on/after REMIND_DAY, to owners who haven't finished, plus
             one DM to Evelyn listing those owners (she writes them herself).
  4. SUMMARY the thread's ONE results reply, edited in place, a red ❗ only
             on what changed since the last edit. No other reply (Eve 12/9).
  5. CLOSE   once, on/after CLOSE_DAY: DM Evelyn the unfinished owners'
             lists (not in the thread: it is ONE edited post, Eve 12/9).

DRY RUN (default) sends nothing and removes nobody: it prints every message.
--test-to <uid> sends EVERYTHING (owner DMs and channel posts) to that one
person instead, and never deactivates anyone -- the end-to-end rehearsal.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from typing import Dict, List, Optional

from automations.owner_rep_audit import config as C
from automations.owner_rep_audit import messages as M
from automations.owner_rep_audit import replies as R

ACTIVE = ("sent", "selected", "unclear")


def month_key(day: dt.date) -> str:
    return day.strftime("%Y-%m")


def month_label(day: dt.date) -> str:
    return day.strftime("%B %Y")


def state_path(day: dt.date):
    return C.STATE_DIR / f"{month_key(day)}.json"


def load_state(day: dt.date) -> Optional[dict]:
    try:
        return json.loads(state_path(day).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def save_state(day: dt.date, st: dict) -> None:
    C.STATE_DIR.mkdir(parents=True, exist_ok=True)
    state_path(day).write_text(json.dumps(st, indent=1), encoding="utf-8")


def due(st: Optional[dict], day: dt.date) -> List[str]:
    """Which steps this run owes. Pure: the tests pin the calendar."""
    if st is None:
        return ["start", "summary"] if day.day >= C.SEND_DAY else []
    steps = ["poll"]
    if day.day >= C.REMIND_DAY and not st.get("reminded"):
        steps.append("remind")
    steps.append("summary")
    if day.day >= C.CLOSE_DAY and not st.get("closed"):
        steps.append("close")
    return steps


def apply_reply(o: dict, text: str, today: dt.date) -> tuple:
    """(new status, owner-facing answer, names to remove). Pure."""
    names = [r["name"] for r in o["reps"]]
    kind, good, bad = R.parse(text, len(names), bool(o.get("selected")))
    if kind == R.SELECT:
        o["selected"] = good
        return "selected", M.confirm_prompt([names[i - 1] for i in good], bad), []
    if kind == R.CONFIRM:
        picked = [names[i - 1] for i in o["selected"]]
        o["confirmed_on"] = f"{today.month}/{today.day}"
        return "done", M.done(picked), picked
    if kind == R.NONE:
        o["confirmed_on"] = f"{today.month}/{today.day}"
        o["selected"] = []
        return "done", M.none_ack(), []
    if o.get("status") == "selected":
        return "selected", M.awaiting_remove(), []
    return "unclear", M.unclear(), []


class Out:
    """Where messages go. Dry: print. Test: everything to one person. Live:
    owners get DMs, the channel gets the thread."""

    def __init__(self, mode: str, test_to: str = ""):
        self.mode, self.test_to = mode, test_to
        self.cli = None
        if mode != "dry":
            from automations.owner_rep_audit import slack_ops as S
            self.S, self.cli = S, S.lucy()
        self._test_dm = None

    def _dm_channel(self, uid: str) -> str:
        if self.mode == "test":
            if not self._test_dm:
                self._test_dm = self.S.open_dm(self.cli, self.test_to)
            return self._test_dm
        return self.S.open_dm(self.cli, uid)

    def dm(self, uid: str, text: str, label: str) -> Optional[tuple]:
        if self.mode == "dry":
            print(f"\n--- DM to {label} ({uid}) ---\n{text}")
            return None
        if self.mode == "test":
            text = f"[TEST · would go to {label}]\n{text}"
        ch = self._dm_channel(uid)
        return ch, self.S.send(self.cli, ch, text)

    def reply_dm(self, o: dict, text: str) -> None:
        if self.mode == "dry":
            print(f"\n--- reply to {o['owner']} ---\n{text}")
            return
        if self.mode == "test":
            text = f"[TEST · reply to {o['owner']}]\n{text}"
        self.S.send(self.cli, o["dm_channel"], text)

    def channel(self, text: str, thread_ts: str = None) -> Optional[str]:
        if self.mode == "dry":
            print(f"\n--- #l10-alphalete{' (thread)' if thread_ts else ''} ---\n{text}")
            return None
        ch = self._dm_channel("") if self.mode == "test" else C.CHANNEL
        if self.mode == "test":
            text = "[TEST · would go to #l10-alphalete]\n" + text
        return self.S.send(self.cli, ch, text, thread_ts=thread_ts)

    def edit(self, ts: str, text: str) -> None:
        if self.mode == "dry" or not ts:
            return
        ch = self._dm_channel("") if self.mode == "test" else C.CHANNEL
        if self.mode == "test":
            text = "[TEST · would go to #l10-alphalete]\n" + text
        self.cli.chat_update(channel=ch, ts=ts, text=text)


# ----------------------------------------------------------------- the steps

def start(day: dt.date, out: Out, rosters_json: str = "", only=None) -> dict:
    from automations.owner_rep_audit import roster as RO
    if rosters_json:
        rows = json.loads(open(rosters_json, encoding="utf-8").read())
    else:
        got = RO.read_all(only=only)
        RO.dump(got, C.STATE_DIR / f"rosters-{day.isoformat()}.json")
        rows = [g.__dict__ for g in got]
    users = []
    try:
        from automations.ao_cleanup.slack_read import all_users
        users = all_users()
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠ couldn't list AO Slack members ({type(e).__name__}): "
              "owners can't be matched, so nobody gets a DM")
    from automations.owner_rep_audit.sellers import recent_sellers
    from automations.owner_rep_audit.slack_ops import protected_and_missing
    # raises: no list goes out unfiltered
    protected, no_account = protected_and_missing(users=users)
    if no_account:
        print(f"  ⚠ on Camila's list, no Slack account: {', '.join(no_account)}")
        out.dm(C.EVELYN, M.staff_without_account(no_account), "Evelyn")
    sellers = recent_sellers(day)
    if sellers is not None:
        print(f"  {len(sellers)} reps sold in the last 30 days (Tableau order log)")
    st = {"month": month_label(day), "started": day.isoformat(),
          "mode": out.mode, "offices": {}}
    for r in rows:
        o = {k: r.get(k, "") for k in ("office", "owner", "company", "access",
                                         "note")}
        o.update(reps=r.get("reps") or [], selected=[], removed=[], log=[])
        st["offices"][o["office"]] = o
        if o["access"] != "granted":
            o["status"] = "no_access"
            continue
        _open_office(o, users, protected, sellers, out, st["month"])
    st["thread_ts"] = out.channel(M.thread_intro(st["month"]))
    st["announced"] = _finished(st)    # they're all in the first summary
    return st


def _open_office(o: dict, users: list, protected, sellers, out: "Out",
                 month: str) -> None:
    """Find the owner in Slack and DM them their list (or mark why not)."""
    from automations.owner_rep_audit.slack_ops import find_owner, in_slack
    from automations.owner_rep_audit.sellers import drop_sellers
    o["slack_id"] = find_owner(o["owner"], users) if users else None
    if not o["slack_id"]:
        o["status"] = "no_slack"
        print(f"  ! {o['owner']} ({o['office']}): no unique Slack match "
              "- add their id to resources/owner-slack-ids.md")
        return
    ov_count = len(o["reps"])
    o["reps"] = [r for r in in_slack(o["reps"], users, o["slack_id"])
                 if r["slack_id"] not in protected]
    in_sl = len(o["reps"])
    o["reps"] = drop_sellers(o["reps"], sellers)
    print(f"  {o['office']} {o['owner']}: {ov_count} active in OwnerVille"
          f" -> {in_sl} still in Slack -> {len(o['reps'])} with no sale"
          " in 30 days")
    if not o["reps"]:
        o["status"] = "done"           # nobody left in Slack, nothing to ask
        return
    sent = out.dm(o["slack_id"],
                  M.owner_dm(o["owner"], [x["name"] for x in o["reps"]],
                             month), o["owner"])
    if sent:
        o["dm_channel"], o["dm_ts"] = sent
        o["last_seen_ts"] = o["dm_ts"]
    o["status"] = "sent"


def retry_no_slack(day: dt.date, out: "Out") -> int:
    """Owners this month's run couldn't find in Slack get their DM now, if the
    owner-slack-ids file finds them (Eve 2026-12-04: the 13 found by the file
    fix get it this month, not in January). Everyone else is untouched."""
    st = load_state(day)
    if not st:
        print("no state for this month -- nothing to retry")
        return 1
    if out.mode != "dry" and st.get("mode") != out.mode:
        print(f"state is {st.get('mode')!r}, not {out.mode!r} -- refusing")
        return 1
    from automations.ao_cleanup.slack_read import all_users
    from automations.owner_rep_audit.sellers import recent_sellers
    from automations.owner_rep_audit.slack_ops import protected_and_missing
    users = all_users()
    protected, _ = protected_and_missing(users=users)
    sellers = recent_sellers(day)
    waiting = [o for o in st["offices"].values() if o.get("status") == "no_slack"]
    for o in waiting:
        _open_office(o, users, protected, sellers, out, st["month"])
        o.setdefault("log", []).append(f"retried {day.isoformat()}: {o['status']}")
        if out.mode != "dry":
            save_state(day, st)
    now = sum(1 for o in waiting if o["status"] != "no_slack")
    print(f"retry: {len(waiting)} without Slack -> {now} found "
          f"({sum(1 for o in waiting if o['status'] == 'sent')} DMs sent)")
    if out.mode != "dry":
        summary(st, out)
        save_state(day, st)
    return 0


def remove(o: dict, names: List[str], out: Out) -> None:
    from automations.owner_rep_audit import slack_ops as S
    from automations.ao_cleanup.slack_read import all_users
    users = all_users()
    try:
        protected = S.protected_ids(users=users)
    except Exception as e:  # noqa: BLE001
        o["log"].append(f"nobody removed, staff check failed: {type(e).__name__}")
        o["kept"] = list(dict.fromkeys(names))
        o["removed"] = []
        return
    removed, kept = [], []
    for name in dict.fromkeys(names):
        rep = next(r for r in o["reps"] if r["name"] == name)
        acct = S.find_rep(rep, users)
        if not acct:
            res = "not in Slack"
        elif acct["id"] in protected:
            res = f"kept, protected staff {acct['id']}"
            kept.append(name)
        elif out.mode != "live":
            res = f"would deactivate {acct['id']}"
            removed.append(name)
        else:
            res = S.deactivate(acct["id"])
            if res == "ok":
                removed.append(name)
        o["log"].append(f"{name}: slack {res}")
    o["removed"], o["kept"] = removed, kept


def poll(st: dict, out: Out, today: dt.date) -> None:
    # A month opened before updates existed: whoever finished is already in its
    # summary, so only owners who finish from here on get an update.
    st.setdefault("announced", _finished(st))
    if out.mode == "dry":
        return
    from automations.owner_rep_audit import slack_ops as S
    for o in st["offices"].values():
        if o.get("status") not in ACTIVE or not o.get("dm_channel"):
            continue
        uid = out.test_to if out.mode == "test" else o["slack_id"]
        for m in S.owner_messages(out.cli, o["dm_channel"], uid,
                                  o["last_seen_ts"]):
            o["last_seen_ts"] = m["ts"]
            if o["status"] == "done":
                break
            status, answer, picked = apply_reply(o, m.get("text", ""), today)
            o["status"] = status
            if picked:
                remove(o, picked, out)
                answer = M.done(o["removed"], o.get("kept", []))
            out.reply_dm(o, answer)


def remind(st: dict, out: Out) -> None:
    for o in st["offices"].values():
        if o.get("status") in ACTIVE:
            text = (M.awaiting_remove() if o["status"] == "selected"
                    else M.reminder(o["owner"]))
            if o.get("dm_channel"):
                out.reply_dm(o, text)
            else:
                out.dm(o["slack_id"], text, o["owner"])
    # Owners Lucy couldn't DM at all (no Slack match) never got the list, so
    # they belong on Evelyn's heads-up too.
    quiet = [o for o in st["offices"].values()
             if o.get("status") in ACTIVE + ("no_slack",)]
    if quiet:
        out.dm(C.EVELYN, M.heads_up_for_evelyn(quiet), "Evelyn")
    st["reminded"] = True


def _summary_rows(st: dict) -> List[dict]:
    return [o for o in st["offices"].values()
            if o.get("status") not in ("no_access",)]


def _finished(st: dict) -> List[str]:
    return [k for k, o in st["offices"].items() if o.get("status") == "done"]


def summary(st: dict, out: Out, today: Optional[dt.date] = None) -> None:
    """The thread's ONE results post, edited in place (Eve 12/9: no reply per
    day in the thread, not even a tag). A red ❗ marks what changed since the
    last edit. A day with nothing new leaves the post alone, so the ❗ stay on
    the last change; the next day with news rebuilds the text: old ❗ out, new
    ❗ in. The first post of the month carries no ❗."""
    rows = _summary_rows(st)
    announced = st.get("announced", [])
    fresh = [k for k in _finished(st) if k not in announced]
    first = not st.get("summary_ts")
    now, before = M.counts(rows), st.get("counts")
    changed = bool(fresh) or (before is not None and before != now)
    if first or changed:
        day = today or dt.date.today()
        text = M.summary(rows, flagged=set() if first else set(fresh),
                         before=None if first else before,
                         changed_on=None if first else day)
        if text != st.get("summary_text"):
            if first:
                st["summary_ts"] = out.channel(text, thread_ts=st.get("thread_ts"))
            else:
                out.edit(st["summary_ts"], text)
            st["summary_text"] = text
    st["counts"] = now
    st["announced"] = announced + fresh


def last_change(rows: List[dict], today: dt.date):
    """(day, office ids) of the most recent answers, from each finished owner's
    confirmed_on "M/D". (None, set()) when nobody finished. Pure."""
    from automations.shared.near_year import near_date
    days = {}
    for o in rows:
        if o.get("status") == "done" and o.get("confirmed_on"):
            m, d = (int(x) for x in o["confirmed_on"].split("/"))
            days.setdefault(near_date(m, d, today, ahead=1), set()).add(o["office"])
    if not days:
        return None, set()
    day = max(days)
    return day, days[day]


def refresh_summary(today: dt.date, out) -> int:
    """Re-render the month's summary and edit the existing post (Eve 12/1:
    the new one-name-per-line layout on the post already in the thread).
    The ❗ go on the owners who answered on the latest answer day, with its
    "Last change" line (Eve 12/9: a plain rewrite looked like nothing moved).
    Only the edit: no poll, no update reply, so nothing else moves."""
    st = load_state(today)
    if not st or not st.get("summary_ts"):
        print("no summary post this month yet, nothing to refresh")
        return 0
    rows = _summary_rows(st)
    day, flagged = last_change(rows, today)
    text = M.summary(rows, flagged=flagged, changed_on=day)
    if out is None:
        print(text)
        return 0
    out.edit(st["summary_ts"], text)
    st["summary_text"] = text
    save_state(today, st)
    print(f"summary {st['summary_ts']} rewritten in place")
    return 0


def close(st: dict, out: Out) -> None:
    left = [dict(o, reps=[r["name"] for r in o["reps"]])
            for o in st["offices"].values()
            if o.get("status") in ACTIVE + ("no_slack",)]
    if left:
        # By DM, not in the thread: the thread is ONE edited post (Eve 12/9).
        sent = out.dm(C.EVELYN, M.pending_for_evelyn(left), "Evelyn")
        st["pending_dm"] = list(sent) if sent else None
    st["closed"] = True


def extra_replies(msgs: List[dict], me: str, keep: set) -> List[str]:
    """The ts of every one of Lucy's own replies in the thread except the
    intro and the summary: the thread is ONE edited post (Eve 12/9). Old
    "Update: ..." replies, old "@Eve - updates on" tags and the day-8 "Still
    waiting" lists all go. Other people's replies are never touched. Pure."""
    return [m["ts"] for m in msgs
            if m.get("user") == me and m["ts"] not in keep]


def delete_old_updates(today: dt.date) -> int:
    """Leave only the intro + the summary in this month's thread (Eve 12/9),
    then rewrite the summary. A day-8 "Still waiting" list that was posted in
    the thread goes to Evelyn by DM first, so it isn't lost."""
    st = load_state(today)
    if not st or not st.get("thread_ts"):
        print("no thread this month, nothing to delete")
        return 0
    out = Out("live", "")
    if st.get("pending_ts") and not st.get("pending_dm"):
        left = [dict(o, reps=[r["name"] for r in o["reps"]])
                for o in st["offices"].values()
                if o.get("status") in ACTIVE + ("no_slack",)]
        if left:
            st["pending_dm"] = list(out.dm(C.EVELYN, M.pending_for_evelyn(left),
                                           "Evelyn"))
            print(f"day-8 list sent to Evelyn by DM ({len(left)} owners)")
        save_state(today, st)
    cli = out.cli
    me = cli.auth_test()["user_id"]
    msgs = cli.conversations_replies(channel=C.CHANNEL, ts=st["thread_ts"],
                                     limit=200).get("messages", [])
    gone = extra_replies(msgs, me, {st.get("thread_ts"), st.get("summary_ts")})
    for ts in gone:
        cli.chat_delete(channel=C.CHANNEL, ts=ts)
    print(f"deleted {len(gone)} extra replies from thread {st['thread_ts']}")
    return refresh_summary(today, out)


def check_protected() -> int:
    """READ-ONLY: who this machine's token protects. Reads Slack and prints;
    no DMs, no replies read, no state, nobody deactivated."""
    from automations.ao_cleanup.slack_read import all_users, client
    from automations.owner_rep_audit import slack_ops as S
    cli = client()
    chans = S.visible_channels(cli)
    staff = [c for c in chans if S.STAFF_CHANNEL.search(c.get("name") or "")]
    ids, no_account = S.protected_and_missing(cli, all_users(cli))
    listed = S.file_ids()
    print(f"CHECK channels visible {len(chans)}, recruiting {len(staff)}")
    print(f"CHECK protected {len(ids)}, from the file {len(listed)}, "
          f"from channels or Camila's list only {len(ids - listed)}")
    print(f"CHECK on Camila's list with no Slack account: {no_account or 'nobody'}")
    for c in sorted(staff, key=lambda x: x.get("name") or ""):
        print(f"CHECK channel {c.get('name')}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", action="store_true",
                    help="really send (with --test-to: only to that person)")
    ap.add_argument("--test-to", default="",
                    help="Slack member id that receives EVERYTHING instead")
    ap.add_argument("--date", help="pretend today is YYYY-MM-DD")
    ap.add_argument("--rosters", help="reuse a rosters-*.json instead of "
                                      "reading OwnerVille")
    ap.add_argument("--only", nargs="*", help="limit to these office numbers")
    ap.add_argument("--show", action="store_true", help="print the state")
    ap.add_argument("--check-protected", action="store_true",
                    help="read-only: print who this machine protects, then stop")
    ap.add_argument("--ov-status", action="store_true",
                    help="read-only: where review_people.json stands in OwnerVille")
    ap.add_argument("--refresh-summary", action="store_true",
                    help="with --live: only rewrite this month's summary post "
                         "in place (e.g. after a format change). No polling, "
                         "no DMs, no removals, no new posts.")
    ap.add_argument("--retry-no-slack", action="store_true",
                    help="DM this month's owners that weren't found in Slack, "
                         "if they can be found now. Nobody else is touched.")
    ap.add_argument("--delete-old-updates", action="store_true",
                    help="with --live: leave only the intro + summary in this month's "
                         "thread (day-8 list goes to Evelyn by DM), then rewrite "
                         "the summary")
    a = ap.parse_args(argv)

    if a.check_protected:
        return check_protected()
    if a.ov_status:
        from automations.owner_rep_audit import ov_status
        return ov_status.main()
    today = dt.date.fromisoformat(a.date) if a.date else dt.date.today()
    if a.show:
        print(json.dumps(load_state(today), indent=1)[:20000])
        return 0
    mode = "dry" if not a.live else ("test" if a.test_to else "live")
    if mode == "test" and len(a.only or []) != 1:
        # Every test DM lands in ONE conversation, so two offices would read
        # each other's answers. One office per rehearsal.
        print("--test-to needs --only with exactly ONE office number")
        return 2
    if mode == "live" and month_key(today) < C.FIRST_LIVE_MONTH:
        print(f"owner rep audit · {today} · live starts {C.FIRST_LIVE_MONTH} "
              "— nothing to do yet")
        return 0
    if a.delete_old_updates:
        if mode != "live":
            print("--delete-old-updates needs --live (and no --test-to)")
            return 2
        return delete_old_updates(today)
    if a.refresh_summary:
        return refresh_summary(today, Out(mode, a.test_to) if mode != "dry" else None)
    out = Out(mode, a.test_to)
    if a.retry_no_slack:
        return retry_no_slack(today, out)
    st = load_state(today) if mode != "dry" else None
    if st and st.get("mode") != mode:
        print(f"this month's state was made in {st.get('mode')!r} mode, not "
              f"{mode!r} — refusing to mix them. Move {state_path(today)} "
              "aside to start over.")
        return 1
    steps = due(st, today) if mode != "dry" else ["start", "summary", "close"]
    print(f"owner rep audit · {today} · {mode} · steps: {', '.join(steps) or 'none'}")
    for step in steps:
        if step == "start":
            st = start(today, out, a.rosters or "", a.only)
        elif step == "poll":
            poll(st, out, today)
        elif step == "remind":
            remind(st, out)
        elif step == "summary":
            summary(st, out, today)
        elif step == "close":
            close(st, out)
        if st is not None and mode != "dry":
            save_state(today, st)
    if st:
        counts: Dict[str, int] = {}
        for o in st["offices"].values():
            counts[o["status"]] = counts.get(o["status"], 0) + 1
        print("status:", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
