"""Watch the ownerville Office Access list and say when a captainship ICD
becomes reachable.

WHY THIS EXISTS (Eve, 2026-08-25). The knock sections of the five fiber
captainship reports run on offices the reporting account (`rhidalgo`) has
Office Access to. Sixteen of the thirty-five ICDs did not have it; Eve asked for
them and the grants arrive one at a time, over days, from someone else's
console. Her instruction was to ship the reports with the offices we already
have and "andá agregando a medida que nos otorgan acceso".

The ADDING half needs no code and no list: the knock boards are built from the
Org Sales Board roster, so the morning an office is granted, the impersonation
that used to fail simply works and that ICD appears in its captain's email on
its own. What was missing is KNOWING — nobody watches ownerville's permission
table, and a grant that lands on a Tuesday would otherwise be noticed whenever
someone happened to reopen the report.

So this job answers one question on a schedule: what changed since last time?

  * an ICD that went missing/pending -> ok is announced (it is now in the
    reports), and the count for its captainship goes up
  * an ICD that went ok -> missing is announced LOUDLY: access was revoked, or
    the office was closed, and its captain's totals just lost an office
  * nothing changed -> silent. A watcher that posts "still 19 of 35" every few
    hours trains everyone to ignore it.

READ-ONLY. It impersonates nobody, writes no Sheet, sends no mail. What it does
touch is the ownerville SESSION — one per account, and reaching the Office
Access page re-establishes it in master mode, which would corrupt a knocks
capture running at that moment. Hence the wait: the run blocks until the
ownerville modules are done, and skips (exit 0, says so) rather than barging in.

    python -m automations.knocks_access_watch.run
    python -m automations.knocks_access_watch.run --post
    python -m automations.knocks_access_watch.run --no-wait      # laptop check
    python -m automations.knocks_access_watch.run --show         # last snapshot
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import platform
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.knocks_access_watch import audit as A

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "output" / "knocks_access_watch"
STATE_PATH = OUT_DIR / "state.json"

# Its own Chrome profile, like the knocks capture's: the shared one is
# first-come-first-served and this job runs unattended alongside others. Login
# still comes from the shared ownerville storage_state, so a fresh dir needs no
# seeding of its own.
PROFILE_DIR = (REPO_ROOT / "automations" / "uploaded"
               / ".browser_profile_knocks_access")

CHANNEL = "C0BK5PRG259"          # #claudecorrections-and-requests

_LABEL = {A.OK: "granted", A.PENDING: "requested, not granted",
          A.MISSING: "not on the list",
          A.MASTER: "the login's own office (no grant needed)"}


# --------------------------------------------------------------------------
# snapshot
# --------------------------------------------------------------------------

def load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — no snapshot = first run, everything new
        return {}


def save_state(report: dict, when: dt.datetime, offices=None) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"checked_at": when.isoformat(timespec="seconds"),
               "statuses": A.statuses(report),
               "counts": {k: list(v) for k, v in A.counts(report).items()},
               # The RAW Office Access rows, so --find can answer "is this
               # office listed, and under what name / with what action?"
               # without opening a session. That question comes up every time
               # a near-miss hint fires, and taking the ownerville session to
               # re-read a table we already read is the one cost worth
               # avoiding here.
               "offices": offices or [],
               "report": report}
    STATE_PATH.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    # A dated copy too: the snapshots are how we'll answer "when did Wayne's
    # offices actually land?" without anyone having kept notes.
    (OUT_DIR / f"access_{when.date().isoformat()}.json").write_text(
        json.dumps(payload, indent=1), encoding="utf-8")


# The only statuses that mean "the report can pull this office today".
_REACHABLE = (A.OK, A.MASTER)


def diff(prev: Dict[str, str], now: Dict[str, str]) -> dict:
    """What moved.

    `gained` = became reachable — the news everyone is waiting for.
    `lost`   = WAS reachable and no longer is — the alarm.
    `moved`  = changed between two un-reachable states (not listed -> request
               sent, or the other way). Worth printing, never worth an alarm.
    `added` / `dropped` = roster churn, kept separate so an owner who simply
               left a captainship never reads as revoked access.

    The moved/lost split is not a nicety: adding the ICD Aliases row for
    "Floyd Rude" moved Wayne Rude from not-listed to request-sent, and a
    two-way rule would have fired ":rotating_light: Office Access LOST" over an
    improvement (2026-08-25). An alarm has to be true every time or it stops
    being read."""
    gained, lost, moved, added, dropped = [], [], [], [], []
    for key, status in sorted(now.items()):
        was = prev.get(key)
        if was is None:
            added.append((key, status))
        elif was != status:
            if status in _REACHABLE and was not in _REACHABLE:
                gained.append((key, was, status))
            elif was in _REACHABLE and status not in _REACHABLE:
                lost.append((key, was, status))
            else:
                moved.append((key, was, status))
    for key, was in sorted(prev.items()):
        if key not in now:
            dropped.append((key, was))
    return {"gained": gained, "lost": lost, "moved": moved,
            "added": added, "dropped": dropped}


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------

def summary_lines(report: dict) -> List[str]:
    out = []
    for key in A.CAPTAINS:
        block = report.get(key)
        if not block:
            continue
        ok, total = A.counts(report)[key]
        gaps = [o for o in block["owners"]
                if o["status"] not in (A.OK, A.MASTER)]
        line = f"{key}: {ok}/{total} reachable"
        if gaps:
            line += " — waiting on " + ", ".join(
                f"{o['display']} ({_LABEL[o['status']]})" for o in gaps)
        out.append(line)
    return out


def _held_office(prev_report: dict, key: str) -> str:
    """"office #23576 (Illumane, Inc.)" — what this owner was reachable AS in
    the previous snapshot, or "" if we can't say.

    `key` is "<captain>/<owner display>", the shape `diff` works in."""
    captain, _, display = str(key).partition("/")
    block = (prev_report or {}).get(captain) or {}
    for o in block.get("owners") or []:
        if o.get("display") == display and o.get("office"):
            company = (o.get("company") or "").strip()
            return (f"office #{o['office']}"
                    + (f" ({company})" if company else ""))
    return ""


def change_text(d: dict, report: dict, prev_report: dict = None) -> Optional[str]:
    """The Slack message, or None when nothing worth saying happened.

    A LOST line NAMES THE OFFICE (2026-09-05). "chan/Kimberly Rodriguez (not on
    the list)" is true and unusable: it doesn't say what was lost, so the first
    move is to go looking for a spelling problem — and the near-miss hint,
    which matches on SURNAME ALONE, helpfully offered "Marcial Rodriguez
    (#22512)", a different person at a different office. daily_rep_breakdown
    reached the same false lead the same morning ("name not found in ownerville
    — it lists: 'marcial rodriguez'"), and an ICD Aliases row written on that
    evidence would have quietly pointed one ICD's knocks at another's.

    The previous snapshot already knows the answer — she was reachable AS
    office #23576, Illumane, Inc. — so an owner who WAS granted and now is not
    has lost a specific grant, and no alias can bring it back. Say which one,
    and say that renaming is not the fix."""
    if not (d["gained"] or d["lost"]):
        return None
    ok = sum(c[0] for c in A.counts(report).values())
    total = sum(c[1] for c in A.counts(report).values())
    parts = []
    if d["gained"]:
        parts.append("*Office Access granted* — these ICDs are now in their "
                     "captainship's knock boards:\n"
                     + "\n".join(f"• {k}" for k, _w, _s in d["gained"]))
    if d["lost"]:
        # NAME THE ICD, NOT THE "captain/ICD" KEY (Megan 2026-09-05: "we never
        # lost access to Chan"). `diff` works in "<captain>/<owner>" keys and
        # this line printed them raw, so "chan/Kimberly Rodriguez" read as two
        # people — or as Chan Park having lost something. He had not: his own
        # office was on the list both days and his captainship was 8 of 9
        # reachable, Kimberly being the one. The captain is CONTEXT (whose
        # board loses a column), never the subject of the alarm.
        lines = []
        for k, _w, s in d["lost"]:
            captain, _, who = str(k).partition("/")
            title = ((prev_report or {}).get(captain) or {}).get("title") \
                or (report.get(captain) or {}).get("title") or captain
            held = _held_office(prev_report, k)
            lines.append(f"• *{who or k}* — on {title}"
                         + (f", was reachable as {held}" if held else "")
                         + f" ({_LABEL.get(s, s)})")
        parts.append("*:rotating_light: Office Access LOST* — these ICDs "
                     "dropped out of their captain's knock board:\n"
                     + "\n".join(lines)
                     + "\n_Only the ICD named above is affected — the "
                     "captainship itself is fine. These were GRANTED at the "
                     "last check and are not now: the grant went away, so an "
                     "ICD Aliases row is not the fix, and any similar-name "
                     "hint is a different office._")
    parts.append(f"Captainship knock coverage is now *{ok} of {total}* ICDs.")
    if ok == total:
        parts.append(":white_check_mark: Every captainship ICD is reachable — "
                     "the summary boards no longer carry the "
                     "\"(N of M ICDs)\" caveat.")
    return "\n\n".join(parts)


def post(text: str, *, dry_run: bool) -> bool:
    """Post to the corrections channel. Refuses from Windows: that machine's
    Slack token is Evelyn's personal account, not Lucy, and everything in this
    channel has to read as Lucy — a post signed by a person looks like a human
    request, not a report. Run it on the mini to post."""
    if dry_run:
        print("\n--- would post to Slack -----------------------------")
        print(text)
        print("-----------------------------------------------------")
        return True
    if platform.system() == "Windows":
        print("\n! not posting from Windows (the token here is Evelyn, not "
              "Lucy). Run this on the mini to post:")
        print("  lucy rerun knocks_access_watch --machine \"Lucy 1\"")
        print(text)
        return False
    from automations.shared import slack_metrics_post as smp
    smp._client().chat_postMessage(channel=CHANNEL, text=text)
    print("  ✓ posted to #claudecorrections-and-requests")
    return True


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def _wait_for_session(logfn=print) -> bool:
    """True when the ownerville session is ours to take. See the module
    docstring: reaching p=901 re-establishes this machine's shared session in
    master mode, so a capture that is mid-impersonation would start scraping
    the wrong office. Waiting is the whole safety story here."""
    from automations.knocks_request.service import wait_for_ownerville
    return wait_for_ownerville(logfn=logfn)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--post", action="store_true",
                    help="Post to #claudecorrections-and-requests when "
                         "something CHANGED (silent otherwise).")
    ap.add_argument("--dry-run", action="store_true",
                    help="With --post: print the message instead of sending.")
    ap.add_argument("--no-wait", action="store_true",
                    help="Don't wait for other ownerville jobs. For a hand "
                         "run on a laptop only — never on the mini.")
    ap.add_argument("--show", action="store_true",
                    help="Print the last snapshot and exit. Opens nothing.")
    ap.add_argument("--find", metavar="TEXT",
                    help="Search the LAST SNAPSHOT's Office Access rows for "
                         "TEXT (owner, company or office number) and print the "
                         "whole row, action column included. Opens nothing.")
    args = ap.parse_args(argv)

    if args.find:
        # Answers "is this office on the list at all, and under what name?" —
        # the question a near-miss hint raises and the summary can't settle.
        # Whole row on purpose: the action column is what separates a GRANTED
        # office from one whose request is still sitting there (Wayne Rude's
        # two offices, 2026-08-25).
        state = load_state()
        rows = state.get("offices")
        if not rows:
            # Older snapshots kept only the classified report. Say so instead
            # of printing nothing and looking like "no match".
            print("this snapshot has no raw Office Access rows — run the watch "
                  "once more, then --find again")
            return 0
        needle = args.find.lower().strip()
        hits = [r for r in rows if any(needle in (c or "").lower() for c in r)]
        print(f"{len(hits)} row(s) matching {args.find!r} "
              f"(snapshot {state.get('checked_at')}):")
        for r in hits:
            print("  " + " | ".join((c or "").strip() for c in r))
        return 0

    if args.show:
        state = load_state()
        if not state:
            print("no snapshot yet — run it once without --show")
            return 0
        print(f"last checked: {state.get('checked_at')}")
        for line in summary_lines(state.get("report") or {}):
            print("  " + line)
        return 0

    if not args.no_wait and not _wait_for_session():
        # Not a failure: the capture is still working and this job is a
        # nicety. Exit 0 so the orchestrator doesn't paint a red card over a
        # deliberate yield (the dead-source rule — ping, don't fail).
        print("ownerville is busy with the knock pulls — skipping this pass; "
              "the next one picks it up")
        return 0

    from automations.shared.tableau_patchright import ownerville_session
    print("reading Office Access on the reporting account (read-only)…")
    with ownerville_session(verbose=True, profile_dir=PROFILE_DIR) as page:
        data = A.audit(page)
    report = data["report"]
    now = dt.datetime.now()

    prev = load_state()
    d = diff(prev.get("statuses") or {}, A.statuses(report))
    print(f"\n{len(data['offices'])} office(s) on the access list")
    for line in summary_lines(report):
        print("  " + line)

    # The actionable half of a "not on the list": ownerville rows carrying this
    # owner's surname. An office granted under a DIFFERENT spelling reads as no
    # access at all, and that is the one case the ICD Aliases sheet fixes — but
    # you cannot tell it from a missing grant unless the near-misses are
    # printed. Wayne Rude is the case: ownerville has him as "Floyd Rude"
    # (2026-08-25), so his granted office looked like an ungranted one.
    hints = [(f"{key}/{o['display']}", o["near"])
             for key, block in report.items() for o in block["owners"]
             if o["status"] == A.MISSING and o.get("near")]
    if hints:
        print("\n  NOT LISTED, but ownerville has a similar name — check "
              "whether this is an ICD Aliases row rather than a missing "
              "grant:")
        for who, near in hints:
            print(f"    ? {who} -> ownerville: {', '.join(near)}")

    if d["gained"]:
        print("\n  NEW ACCESS since the last check:")
        for key, was, _s in d["gained"]:
            print(f"    + {key}  (was: {_LABEL.get(was, was)})")
    if d["lost"]:
        print("\n  ACCESS LOST since the last check:")
        for key, _w, status in d["lost"]:
            print(f"    - {key}  (now: {_LABEL.get(status, status)})")
    if d.get("moved"):
        print("\n  moved, but still not reachable:")
        for key, was, status in d["moved"]:
            print(f"    ~ {key}: {_LABEL.get(was, was)} -> "
                  f"{_LABEL.get(status, status)}")
    if d["added"]:
        print(f"\n  {len(d['added'])} owner(s) new to a roster (not an access "
              "change):")
        for key, status in d["added"]:
            print(f"    · {key} — {_LABEL.get(status, status)}")
    if d["dropped"]:
        print(f"\n  {len(d['dropped'])} owner(s) no longer on a roster")
    if not prev:
        print("\n  (first run — recorded as the baseline, nothing announced)")

    save_state(report, now, data["offices"])

    if args.post and prev:
        text = change_text(d, report, prev.get("report") or {})
        if text:
            post(text, dry_run=args.dry_run)
        else:
            print("\nnothing changed — staying quiet")

    print("\n=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
