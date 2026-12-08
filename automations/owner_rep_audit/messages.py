"""Every text this job sends. Pure functions so the tests pin the wording.

Owner DMs are short and in English (the AO workspace language). The channel
posts follow the Late Join Audit style Eve picked on 10/1: little text, one
line per office, names under `>`.
"""
from __future__ import annotations

from typing import Dict, List

from automations.owner_rep_audit import config as C


def first_name(owner: str) -> str:
    return (owner or "").split()[0].title() if owner else "there"


def owner_dm(owner: str, reps: List[str], month: str) -> str:
    lines = "\n".join(f"{i}. {r}" for i, r in enumerate(reps, 1))
    return (f"Hi {first_name(owner)}! Monthly roster check ({month}).\n"
            f"These reps from your office still have access to our Slack:\n\n{lines}\n\n"
            "Reply with the *numbers* of anyone who is no longer with you "
            "(e.g. `3, 7`). If everyone is still active, reply `none`.")


def confirm_prompt(names: List[str], bad: List[int]) -> str:
    who = "\n".join(f"• {n}" for n in names)
    extra = (f"\n_(ignored {', '.join(map(str, bad))}: not on the list)_"
             if bad else "")
    return (f"Got it, these would be removed from Slack:\n{who}"
            f"{extra}\n\nReply *{C.CONFIRM_WORD}* to confirm, or send the "
            "numbers again to change the list.")


def done(names: List[str], kept: List[str] = ()) -> str:
    text = ("Done! Removed from Slack:\n" + "\n".join(f"• {n}" for n in names)
            if names else "Nobody was removed from Slack.")
    if kept:
        text += ("\n\nThese stay, they work on the recruiting team:\n"
                 + "\n".join(f"• {n}" for n in kept))
    return text + "\nThanks for keeping things clean!"


def _kept_line(offices: List[Dict]) -> List[str]:
    kept = [f"{n} ({o['owner']})" for o in offices for n in o.get("kept", [])]
    return ["🛡️ Kept, recruiting team: " + ", ".join(kept)] if kept else []


def none_ack() -> str:
    return "Thanks! Nobody removed this month."


def unclear() -> str:
    return ("Sorry, I couldn't read that. Reply with the *numbers* from the "
            "list (e.g. `3, 7`), or `none` if everyone is still active.")


def awaiting_remove() -> str:
    return (f"Just checking: reply *{C.CONFIRM_WORD}* to remove the reps "
            "above, or send new numbers to change the list.")


def reminder(owner: str) -> str:
    return (f"Hi {first_name(owner)}, quick reminder about the roster check "
            "above: reply with the numbers of anyone who left, or `none`.")


def staff_without_account(names: List[str]) -> str:
    """Camila's list says they're our recruiters, but no Slack account matches
    their email or name, so the audit can't protect them."""
    return ("These people are on Camila's recruiter list but I can't find their "
            "Slack account, so they aren't protected from the owner rep audit. "
            "Please check their email in the Excel: " + ", ".join(names))


def heads_up_for_evelyn(offices: List[Dict]) -> str:
    """Day 4, a DM to Evelyn (Eve 10/12): the owners who haven't finished, so
    she can write to them personally before the close. Names only -- their rep
    lists come in the day-8 thread post.

    offices: [{owner, office, slack_id, status}]"""
    out = ["Heads-up: these owners haven't answered the monthly roster check "
           "yet. Reminder sent today; a personal message from you would help:"]
    for o in offices:
        why = {"no_slack": "no Slack account found, Lucy couldn't DM them",
               "unclear": "answered, but unclear",
               "selected": f"picked names, never sent {C.CONFIRM_WORD}"
               }.get(o["status"], "no reply")
        tag = f" <@{o['slack_id']}>" if o.get("slack_id") else ""
        out.append(f"• *{o['owner']}* ({o['office']}){tag} · {why}")
    return "\n".join(out)


def thread_title(month: str) -> str:
    return C.THREAD_TITLE.format(month=month)


def thread_intro(month: str) -> str:
    return (f"{thread_title(month)}\n_Informative only. Each owner confirms "
            "their own terminations; Lucy removes them from Slack. "
            "Nothing to approve here._")


def _who(o: Dict) -> str:
    """'ALANTE ATKINS' reads as shouting in a long list; mixed-case names
    (McBroom, UI Haque) stay as typed."""
    name = o["owner"].title() if o["owner"].isupper() else o["owner"]
    return f"{name} ({o['office']})"


NEW = "❗"   # red ❗: what changed since the last edit (Eve 12/8)


def _list(title: str, offices: List[Dict], flagged=frozenset()) -> List[str]:
    """A section header and one owner per line (Eve 12/1: the comma run of 88
    names was unreadable)."""
    return ["", f"*{title} ({len(offices)})*"] + [
        f"> {NEW + ' ' if o['office'] in flagged else ''}{_who(o)}"
        for o in offices]


def counts(offices: List[Dict]) -> Dict[str, int]:
    done_ = [o for o in offices if o["status"] == "done" and o["removed"]]
    return {"removed": sum(len(o["removed"]) for o in done_),
            "offices": len(done_),
            "clean": sum(1 for o in offices
                         if o["status"] == "done" and not o["removed"]),
            "waiting": sum(1 for o in offices if o["status"] != "done")}


def summary(offices: List[Dict], flagged=frozenset(), before=None) -> str:
    """The month's results: the ONE post of the thread, edited in place each
    run (Eve 12/8: no more "Update" replies). The counts as bullets on top,
    then each list one name per line.

    flagged: office ids that finished since the last edit -> a red ❗ on their
    line. before: the counts at the last edit -> a ❗ on each count that moved.
    Last run's ❗ are gone because the text is rebuilt from scratch.

    offices: [{owner, office, status, removed:[names], confirmed_on}]"""
    done_ = [o for o in offices if o["status"] == "done" and o["removed"]]
    clean = [o for o in offices if o["status"] == "done" and not o["removed"]]
    waiting = [o for o in offices if o["status"] != "done"]
    c = counts(offices)

    def mark(*keys):
        moved = before is not None and any(before.get(k) != c[k] for k in keys)
        return f" {NEW}" if moved else ""
    n = c["removed"]
    out = [f"*{C.SUMMARY_HEAD}*",
           f"• Removed from AO: *{n}* {'person' if n == 1 else 'people'} "
           f"({len(done_)} office{'' if len(done_) == 1 else 's'})"
           + mark("removed", "offices"),
           f"• Answered, nobody left: *{len(clean)}*" + mark("clean"),
           f"• No reply yet: *{len(waiting)}*" + mark("waiting")]
    for o in done_:
        flag = f"{NEW} " if o["office"] in flagged else ""
        out += ["", f"{flag}🏢 *{_who(o)}* · Owner confirmed termination "
                    f"{o.get('confirmed_on', '')}".rstrip()]
        out += [f"> {name}" for name in o["removed"]]
    kept = _kept_line(offices)
    if kept:
        out += [""] + kept
    if clean:
        out += _list("✅ Nobody left", clean, flagged)
    if waiting:
        out += _list("⚠️ No reply yet", waiting)
    return "\n".join(out)


def eve_ping(day, changed: bool) -> str:
    """The only reply each run leaves in the thread (Eve 12/8): a tag and
    yes/no. The ❗ in the post above say where."""
    return (f"<@{C.EVELYN}> - updates on {day.month}/{day.day} "
            f"{'✅' if changed else '❌'}")


def pending_for_evelyn(offices: List[Dict]) -> str:
    """Posted (not edited -- an edit doesn't notify) at the close: every owner
    who didn't finish, with the list they were sent, so Evelyn can call them.

    offices: [{owner, office, slack_id, status, reps:[names]}]"""
    out = [f"{C.PENDING_HEAD} <@{C.EVELYN}>: they didn't answer the monthly "
           "roster check (reminder sent). Their lists, to follow up in person:"]
    for o in offices:
        why = {"no_slack": "no Slack account found",
               "unclear": "answered, but unclear",
               "selected": f"picked names, never sent {C.CONFIRM_WORD}"
               }.get(o["status"], "no reply")
        tag = f" <@{o['slack_id']}>" if o.get("slack_id") else ""
        out.append(f"🏢 *{o['owner']}* ({o['office']}){tag} · {why}")
        out += [f"> {i}. {r}" for i, r in enumerate(o["reps"], 1)]
    return "\n".join(out)
