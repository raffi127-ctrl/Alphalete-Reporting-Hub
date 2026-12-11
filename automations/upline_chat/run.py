"""Upline Chat -- Tuesday noon, one iMessage group per new start.

    python -m automations.upline_chat.run              # rehearsal: reads, sends nothing
    python -m automations.upline_chat.run --live       # Lucy 1 only: make the chats
    python -m automations.upline_chat.run --live --only "Zyon Wells"
    python -m automations.upline_chat.run --probe-ui   # Lucy 1: dump Messages' details panel
    python -m automations.upline_chat.run --wednesday           # rehearsal of Wednesday
    python -m automations.upline_chat.run --wednesday --live    # Lucy 1: leaders + leave

On the runner:  lucy rerun upline_chat --dry-run   (rehearsal; --dry-run beats
the entry's --live)  ·  lucy rerun upline_chat --probe-ui

WHAT ONE CHAT IS (Raf's Loom + Megan, 2026-12-05):
  Raf, Bas, JD, Al, Alisson, Tiffani + the new start + their trainer,
  named "<First> Upline Chat", opened with one welcome line. A trainer whose
  number isn't a sure match is left out and named in the chat so somebody adds
  them. Then Lucy leaves -- or, on the scheduled run (--no-leave, Raf
  2026-12-11), STAYS until Wednesday:

WEDNESDAY MORNING (--wednesday; Raf, Slack 2026-12-11, Eve "armalo así"):
  Lucy re-reads the trainer from the New Starts box, adds them to the chat if
  they aren't in it (config.ADD_TRAINER; a failed add falls back to asking
  the support team in the message, never holds the post up), posts
  the new start's leaders off the mind map -- trainer, upline, team leader
  (leaders.py) -- and then leaves. Posted once per chat, ever.

SENDS ONLY FROM LUCY 1 (Megan, 2026-12-05: "don't send any messages from this
machine - it's my personal number"). `--live` refuses on any Mac without the
'Lucy 1' .machine-profile marker, and a rehearsal anywhere but Lucy 1 does not
even open Messages.

NEVER TWICE. Every chat made is recorded in STATE_PATH (week + board name ->
chat id), and an existing group with exactly the same members counts as made.
A re-run the same afternoon picks up only the people the first run missed (a
Tuesday cell filled in late, a number added to the OBCL).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from typing import Dict, List

from automations.upline_chat import config as C
from automations.upline_chat import people as P

PACE_S = 15


def on_lucy_1() -> bool:
    from automations.shared import hub_identity
    return hub_identity._profile().strip().lower() == C.MACHINE.lower()


def _load_state() -> Dict:
    try:
        return json.loads(C.STATE_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save_state(state: Dict) -> None:
    C.STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    C.STATE_PATH.write_text(json.dumps(state, indent=1, sort_keys=True),
                            encoding="utf-8")


def this_monday(today: dt.date) -> dt.date:
    return today - dt.timedelta(days=today.weekday())


def build(today: dt.date, log=print):
    """(tab, monday, uplines, [Chat]) -- every read, no writes."""
    from automations.apex_new_starts import board
    monday = this_monday(today)
    tab, people = board.load(today)
    tab_mon = board.tab_monday(tab, today)
    if tab_mon != monday:
        # pick_tab falls back to the newest tab; for this report that would
        # re-make LAST week's chats. Refuse instead.
        raise SystemExit(
            "This week's sales board tab isn't there yet (newest is %r, for "
            "the week of %s). Nothing made." % (tab, tab_mon))
    uplines = P.load_upline_phones()
    log("Reading the OBCL for new-start numbers ...")
    obcl = P.obcl_phones(monday, log=log)
    here = [p for p in people
            if P._fold(p.roll.get(C.TUESDAY)) in C.HERE_MARKS]
    log("Looking up %d trainer(s) ..." % len({p.trainer for p in here if p.trainer}))
    trainers = P.trainer_book([p.trainer for p in here if p.trainer], log=log)
    return tab, monday, uplines, P.plan(people, uplines, obcl, trainers)


def welcome(c: P.Chat) -> str:
    lines = [C.WELCOME.format(first=c.first)] + c.notes()
    return "\n".join(lines)


def _pretty(num) -> str:
    from automations.swag_welcome.roster import pretty_phone
    return pretty_phone(num) or (num or "")


def describe(c: P.Chat) -> str:
    t = {"upline": "trainer is an upline",
         "added": "trainer %s %s" % (P.strip_parens(c.trainer),
                                     _pretty(c.trainer_phone)),
         "unsure": "trainer %s NOT SURE -> asked in chat"
                   % P.strip_parens(c.trainer),
         "blank": "no trainer on the board -> asked in chat"}.get(
             c.trainer_status, "")
    return "%-28s %-24s %s · %s" % (c.name[:28], c.chat_name, _pretty(c.phone), t)


def main(argv: List[str] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--live", action="store_true",
                    help="make the chats (Lucy 1 only)")
    ap.add_argument("--dry-run", action="store_true",
                    help="rehearsal; wins over --live")
    ap.add_argument("--only", default="",
                    help="one new start, by the name on the board")
    ap.add_argument("--date", default="",
                    help="pretend today is YYYY-MM-DD (rehearsal only)")
    ap.add_argument("--no-leave", action="store_true",
                    help="Lucy stays in the chat after naming it")
    ap.add_argument("--finish", action="store_true",
                    help="only name + leave chats ALREADY made this week; "
                         "never opens a new one")
    ap.add_argument("--skip-chat", default="",
                    help="this week's chat to leave alone from now on (every "
                         "word must be in the name), e.g. Alvizo")
    ap.add_argument("--wednesday", action="store_true",
                    help="Wednesday: add the trainer, post the leaders, leave")
    ap.add_argument("--add-trainer", action="store_true",
                    help="with --wednesday: add a missing trainer even while "
                         "config.ADD_TRAINER is off (the Lucy 1 test)")
    ap.add_argument("--probe-ui", action="store_true",
                    help="Lucy 1: write Messages' details-panel layout to output/")
    a = ap.parse_args(argv)
    live = a.live and not a.dry_run

    if a.probe_ui or live:
        if not on_lucy_1():
            print("REFUSING: this isn't %s. Upline chats send only from Lucy's "
                  "iMessage on %s, never from a person's own Mac."
                  % (C.MACHINE, C.MACHINE))
            return 2
    if a.probe_ui:
        from automations.upline_chat import chat as CH
        try:
            print("Details-panel layout written to", CH.probe())
        except CH.NoAccessibility as exc:
            print("BLOCKED:", exc)
            return 1
        return 0
    if a.skip_chat:
        # Megan 12/9: "we can disregard Jacqueline's chat" -- never looked
        # for again (an unfindable chat costs every pass the whole list).
        if not on_lucy_1():
            print("REFUSING: the chat list lives on Lucy 1.")
            return 2
        state = _load_state()
        week = sorted(state)[-1]
        words = a.skip_chat.lower().split()
        hit = [n for n in state[week] if all(w in n.lower() for w in words)]
        if len(hit) != 1:
            print("--skip-chat %r matches %d people -- skipped none" % (a.skip_chat, len(hit)))
            return 1
        state[week][hit[0]].update(skip=True, note="left alone (Megan %s)"
                                   % dt.date.today().strftime("%m/%d"))
        _save_state(state)
        print("Lucy will leave %s's chat alone from now on." % hit[0])
        return 0
    if a.wednesday:
        return wednesday(a, live)
    if a.finish:
        # Catch-up on chats ALREADY made: no board read, never a new chat.
        # --dry-run walks Messages and says which it can find, clicks nothing.
        if not on_lucy_1():
            print("REFUSING: --finish reads Lucy's own Messages -- Lucy 1 only.")
            return 2
        from automations.upline_chat import chat as CH
        try:
            res = CH.finish_pending(only=a.only, leave=not a.no_leave, click=live,
                                    on_done=_record_finish if live else None)
        except CH.NoAccessibility as exc:
            print("BLOCKED:", exc)     # chats done before this are saved
            return 1
        if live:
            for name, r in res.items():
                if not r.get("found"):
                    _record_finish(name, r)
        bad = [n for n, r in res.items() if not r["renamed"]
               or (not a.no_leave and not r["left"])]
        print("\nNamed %d · left %d · not finished %d" % (
            sum(r["renamed"] for r in res.values()),
            sum(r["left"] for r in res.values()), len(bad)))
        return 1 if (live and bad) else 0
    if live and a.date:
        print("REFUSING: --date is for rehearsals only.")
        return 2

    today = (dt.date.fromisoformat(a.date) if a.date else dt.date.today())
    try:
        tab, monday, uplines, chats = build(today)
    except P.MissingUplines as exc:
        print("STOPPED:", exc)
        return 1
    if a.only:
        want = P._fold(a.only)
        chats = [c for c in chats if P._fold(c.name) == want]
        if not chats:
            print("Nobody called %r in the New Starts box." % a.only)
            return 1

    make = [c for c in chats if not c.skip]
    skipped = [c for c in chats if c.skip]
    print("\n%s · week of %d/%d · %s" % (
        "LIVE" if live else "REHEARSAL (sends nothing)", monday.month,
        monday.day, tab))
    print("Uplines: " + ", ".join("%s %s" % (k, _pretty(v))
                                  for k, v in uplines.items()))
    if not any(c.tuesday for c in chats):
        print("Tuesday's roll call is EMPTY on the board -- nothing to make "
              "yet. Re-run once it's filled in.")
        return 1

    state = _load_state()
    week_key = monday.isoformat()
    done = state.get(week_key, {})
    can_message = on_lucy_1()
    chat_list = None
    if can_message:
        from automations.upline_chat import chat as CH
        try:
            chat_list = CH.pair_chat.list_chats()
        except Exception as exc:  # noqa: BLE001
            print("  (couldn't read Messages' chat list: %s)" % str(exc)[:120])

    results = {"made": [], "already": [], "failed": [], "hand": []}
    # Set by the first chat whose clicks are refused (no Accessibility, or a
    # permission box waiting on Lucy 1's screen): every later chat is still
    # MADE, just not clicked -- so one missing grant costs one wait, not 54.
    ui_blocked = ""
    if can_message:
        from automations.upline_chat import chat as CH
        from automations.new_start_followup import pair_chat
        print("Group Shortcut: %s" % ("installed" if pair_chat.find_shortcut()
                                      else "NOT INSTALLED -- no chat can be opened"))
        if chat_list is not None:
            print("Messages chats readable: %d" % len(chat_list))
    print("\n%d chat(s) to make:" % len(make))
    for c in make:
        print("  " + describe(c))
        prior = done.get(c.name)
        existing = None
        if chat_list is not None:
            from automations.upline_chat import chat as CH
            existing = CH.find_chat(c.recipients, chats=chat_list)
        if prior and prior.get("named") and (prior.get("left", True)
                                             or a.no_leave):
            results["already"].append(c)
            print("      already made %s" % prior.get("at", ""))
            continue
        if a.finish and not (prior and prior.get("chat_id")):
            # --finish is a catch-up run on a later day: someone marked Here
            # since Tuesday must not get a chat on a Wednesday by accident.
            print("      --finish: no chat made for them this week -> skipped")
            continue
        if prior and prior.get("chat_id") and not existing:
            # Made on an earlier run but not finished (not named / not left):
            # finish THAT chat. Never open a second one.
            existing = {"id": prior["chat_id"]}
        if not live:
            if existing:
                print("      (a group with exactly these people already exists "
                      "on Lucy 1 -- would only name it)")
            continue
        if results["made"] or results["failed"]:
            # ~54 new groups from one Apple ID in a row: pace them, so the
            # account doesn't read as a spam burst.
            time.sleep(PACE_S)
        # MAKE only. Naming + leaving is one pass over Messages afterwards
        # (finish_pending): on macOS 26 the details panel is only reachable
        # through the accessibility API, and Lucy finds each chat by its
        # members -- Lucy 1, 2026-12-09.
        out = _make_one(c, existing, leave=not a.no_leave, ui_ok=False)
        done[c.name] = out
        state[week_key] = done
        _save_state(state)
        if out.get("error"):
            results["failed"].append((c, out["error"]))
        else:
            results["made"].append(c)

    if live and results["made"]:
        from automations.upline_chat import chat as CH
        print("\nNaming + leaving the chats:")
        time.sleep(PACE_S)   # let the last group land in the list
        try:
            fin = CH.finish_pending(leave=not a.no_leave, click=True,
                                    on_done=_record_finish)
        except CH.NoAccessibility as exc:
            ui_blocked, fin = str(exc), {}
        except Exception as exc:  # noqa: BLE001 -- chats are made; say so
            print("  naming pass stopped: %s" % str(exc)[:200])
            fin = {}
        for name, r in fin.items():
            if not r.get("found"):
                _record_finish(name, r)
        for c in results["made"]:
            r = fin.get(c.name)
            if not r:
                results["hand"].append((c, "not looked for (the naming pass stopped)"))
            elif not r["renamed"] or (not a.no_leave and not r["left"]):
                results["hand"].append((c, r["note"]))

    if skipped:
        print("\nNo chat for %d:" % len(skipped))
        for c in skipped:
            print("  %-28s %s" % (c.name[:28], c.skip))

    if live:
        print("\nMade %d · already done %d · failed %d" % (
            len(results["made"]), len(results["already"]),
            len(results["failed"])))
        for c, why in results["failed"]:
            print("  FAILED  %s: %s" % (c.name, why))
        if ui_blocked:
            print("\nLucy couldn't click in Messages, so these chats are made "
                  "but NOT named, and Lucy is still in them:\n  " + ui_blocked)
        for c, why in results["hand"]:
            print("  BY HAND %s -> name it %r%s" % (
                c.name, c.chat_name, "" if ui_blocked else " (%s)" % why))
        if results["failed"]:
            return 1
    return 0


def _record_finish(name: str, r: dict) -> None:
    """Write one finish result into this week's state, right away. A miss
    (found=False) only adds the note: it never un-names a chat."""
    state = _load_state()
    week = sorted(state)[-1]
    if name not in state.get(week, {}):
        return
    if r.get("found", True):
        state[week][name].update(named=r["renamed"], left=r["left"], note=r["note"])
    else:
        state[week][name]["note"] = r["note"]
    _save_state(state)


def _make_one(c: P.Chat, existing, leave: bool, ui_ok: bool = True) -> Dict:
    """Open (unless it exists), name, leave. Returns what happened, for state.
    ui_ok False = an earlier chat found the clicks blocked: make it, skip the
    clicks."""
    from automations.upline_chat import chat as CH
    out = {"at": dt.datetime.now().isoformat(timespec="minutes"),
           "chat_name": c.chat_name, "named": False, "left": False}
    text = welcome(c)
    try:
        chat = existing
        if not chat:
            CH.open_group(c.recipients, text)
            chat = CH.wait_for_chat(c.recipients)
            if not chat:
                out["error"] = ("sent the welcome but no group with these %d "
                                "people showed up on Lucy 1 -- check Messages "
                                "(an Android number can't join an iMessage "
                                "group)" % len(c.recipients))
                return out
        out["chat_id"] = chat["id"]
        if not ui_ok:
            return out    # named + left by the finish_pending pass
        try:
            res = CH.name_and_leave(chat["id"], text.split("\n")[0],
                                    c.phone, c.chat_name, leave=leave)
        except CH.NoAccessibility as exc:
            res = {"renamed": False, "left": False, "note": str(exc)}
            out["ui_blocked"] = str(exc)
        out["named"], out["left"] = res["renamed"], res["left"]
        out["note"] = res.get("note", "")
        if res.get("dump"):
            out["note"] += " (layout saved: %s)" % res["dump"]
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)[:300]
    return out


# --------------------------------------------------------------------------
# Wednesday
# --------------------------------------------------------------------------

def wednesday_plan(today: dt.date, done: Dict, log=print) -> Dict[str, Dict]:
    """{board name: {first, trainer, leaders, msg, add_phone, why}} for every
    chat made this week that hasn't had its leaders posted. READ-ONLY.

    `done` is this week's state; empty (a rehearsal off Lucy 1) = everyone
    Tuesday's plan would make a chat for."""
    from automations.apex_new_starts import board
    from automations.upline_chat import leaders as L
    monday = this_monday(today)
    tab, people = board.load(today)
    if board.tab_monday(tab, today) != monday:
        raise SystemExit("This week's sales board tab isn't there yet (newest "
                         "is %r). Nothing done." % tab)
    by_name = {p.name: p for p in people}
    names = [n for n, v in done.items()
             if v.get("chat_id") and not v.get("skip")]
    if not done:
        names = [p.name for p in people
                 if P._fold(p.roll.get(C.TUESDAY)) in C.HERE_MARKS
                 and not p.terminated]
        log("(no chats recorded on this machine -- planning for everyone "
            "Here on Tuesday)")
    log("Building the mind map's tree ...")
    _t, tree = L.load_tree(today, log=lambda *_: None)
    out: Dict[str, Dict] = {}
    for n in names:
        prior = done.get(n, {})
        p = by_name.get(n)
        item = {"first": P.chat_first(n), "trainer": "", "msg": "",
                "add": [], "why": "", "leaders": None}
        if prior.get("leaders_sent"):
            if prior.get("left"):
                continue
            # Posted, but the leave didn't take: never post twice, just leave.
            item["why"] = "leaders already posted %s -- Lucy just leaves" \
                % prior["leaders_sent"]
            out[n] = item
            continue
        out[n] = item
        if p is None:
            item["why"] = "no longer in the New Starts box -- Lucy just leaves"
            continue
        if p.terminated:
            item["why"] = "terminated -- Lucy just leaves"
            continue
        item["trainer"] = (p.trainer or "").strip()
        ld = tree.leaders_for(item["trainer"])
        item["leaders"] = ld
        if ld.empty:
            item["why"] = "STAY: %s -- re-run once it's filled" % ld.why
            continue
        item["msg"] = L.message(item["first"], ld)
    # WHO GOES IN: only the trainer. Raf first asked for the upline and the
    # team leader too, then settled it (Slack 12/11, to Megan's "aren't there
    # enough people in the chat to do 1 manual thing"): "Getting the trainer
    # added is good". The upline and team leader are still NAMED in the
    # message, not added. Never one of the six office uplines (already in).
    wanted = []
    for it in out.values():
        ld = it["leaders"]
        if not it["msg"] or ld is None:
            continue
        # The map's spelling of the trainer (full name) finds a number more
        # often than the box's ('Travis' -> 'Travis Smith').
        for who in (ld.trainer or it["trainer"],):
            if who and not P.upline_for(who):
                it["add"].append([who, None])
                wanted.append(who)
        if it["trainer"]:
            wanted.append(it["trainer"])
    book = P.trainer_book(wanted, log=log) if wanted else P.TrainerBook()
    for it in out.values():
        for i, pair in enumerate(it["add"]):
            pair[1] = P.trainer_phone(pair[0], book)
            if i == 0 and not pair[1] and it["trainer"]:
                pair[1] = P.trainer_phone(it["trainer"], book)
    return out


def _with_ask(msg: str, names: List[str]) -> str:
    names = [P.strip_parens(n) for n in names]
    if not names:
        return msg
    who = names[0] if len(names) == 1 else "%s and %s" % (
        ", ".join(names[:-1]), names[-1])
    return msg + "\n" + C.ADD_ASK.format(names=who)


def wednesday(a, live: bool) -> int:
    today = (dt.date.fromisoformat(a.date) if a.date else dt.date.today())
    if live and a.date:
        print("REFUSING: --date is for rehearsals only.")
        return 2
    state = _load_state()
    week_key = this_monday(today).isoformat()
    done = state.get(week_key, {}) if on_lucy_1() else {}
    plan = wednesday_plan(today, done)
    if a.only:
        words = a.only.lower().split()
        plan = {n: v for n, v in plan.items()
                if all(w in n.lower() for w in words)}
        if len(plan) != 1:
            print("--only %r matches %d chats -- doing none" % (a.only, len(plan)))
            return 1
    add_on = C.ADD_TRAINER or a.add_trainer
    print("\n%s · Wednesday · week of %s · %d chat(s)" % (
        "LIVE" if live else "REHEARSAL (sends nothing)", week_key, len(plan)))
    for n, it in plan.items():
        print("\n  %s" % n)
        if it["why"]:
            print("      %s" % it["why"])
        if it["msg"]:
            for who, phone in it["add"]:
                print("      add %-24s %s" % (P.strip_parens(who)[:24], (
                    "number sure" if phone else "NUMBER NOT SURE -> asked in chat")))
            for line in it["msg"].split("\n"):
                print("      | " + line)
    if not live:
        return 0

    from automations.upline_chat import chat as CH

    def act(name: str, c: Dict) -> str:
        it = plan[name]
        if it["why"].startswith("STAY"):
            return it["why"]
        if not it["msg"]:
            return ""                      # nothing to post: just leave
        in_chat = {P.last10(h) for h in c["handles"]}
        ask = []
        for who, phone in it["add"]:
            if phone and P.last10(phone) in in_chat:
                continue                   # already in it (the trainer, Tuesday)
            if phone and add_on:
                why = CH.add_member_open_chat(phone)
                if not why:
                    in_chat.add(P.last10(phone))
                    continue
                # Never hold the leaders up for it: ask the support team
                # instead, same as with ADD_TRAINER off (Eve 12/11).
                print("      couldn't add %s (%s) -- asked the support team"
                      % (P.strip_parens(who), why))
                CH._details_open()
            ask.append(who)
        CH.send(c["chat_id"], _with_ask(it["msg"], ask))
        st = _load_state()
        st.setdefault(week_key, {}).setdefault(name, {}).update(
            leaders_sent=dt.datetime.now().isoformat(timespec="minutes"))
        _save_state(st)
        time.sleep(3)
        return ""

    try:
        res = CH.finish_pending(leave=True, click=True, act=act,
                                names=set(plan), on_done=_record_finish)
    except CH.NoAccessibility as exc:
        print("BLOCKED:", exc)
        return 1
    for name, r in res.items():
        if not r.get("found"):
            _record_finish(name, r)
    bad = {n: r for n, r in res.items() if not r.get("left")}
    print("\nLeaders posted %d · left %d · Lucy still in %d" % (
        sum(1 for r in res.values() if r.get("acted")),
        sum(1 for r in res.values() if r.get("left")), len(bad)))
    for n, r in bad.items():
        print("  STILL IN  %s: %s" % (n, r.get("note") or "?"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
