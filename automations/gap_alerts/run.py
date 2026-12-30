"""Rep Gap Alerts -- "Reps Over 15 Min Gap", texted every 10 minutes.

    python -m automations.gap_alerts.run                      # PREVIEW (renders,
                                                              # resolves, sends nothing)
    python -m automations.gap_alerts.run --send               # text the group
    python -m automations.gap_alerts.run --force --only rafael
    python -m automations.gap_alerts.run --probe              # dump the raw rows

WHAT IT IS. Carlos has had this card since July as the bottom panel of the
hourly B2B Dispositions post. Raf wants the same signal for his office, on its
own, faster: JUST the gap card, straight into the "Alphalete Partners" iMessage
group, every ten minutes of the selling day. No Today's Activity panel, no Slack
post, no thread. (It shipped at five minutes on 2026-08-26; Raf moved it to ten
the next day -- the cadence lives in config.TICK_MINUTES.)

WHY IT RUNS ON LUCY 1. Because that is where iMessage is set up (Megan). Lucy 1
is the busiest runner, but the group only exists in ITS Messages -- Megan added
alphaletereporting@ to the Partners chat on 8/26, which is what put the room on
that machine at all. Same reason alphalete_sales_board lives there.

THE LOAD IS FENCED, the same four ways the sales-board sweep is:
  1. its OWN browser profile (uploaded/.browser_profile_gap_alerts) so it can never
     collide with the .browser_profile the 4am batch holds;
  2. headless, and one page load per tick -- the card comes from a JSON
     endpoint, not a screenshot, so there is no rendering to wait on;
  3. it only runs inside the knocking window -- Mon-Fri 1:30pm-10:00pm,
     Saturday 10:45am-10:00pm, Sunday not at all. config.py's DAY_/SATURDAY_
     *_HHMM are the truth; this line is a summary and has been wrong before;
  4. a pid lock, so a slow tick is SKIPPED rather than stacked. At ~48 runs a
     day an overlapping-run bug becomes 96.

NEVER TEXTS AN EMPTY CARD. If nobody is over the threshold that is good news,
not news -- and a "no reps over 15 min gap" picture arriving all afternoon is
how a room learns to mute the alert that matters.
[[feedback_never_post_blank]]

Python 3.9-safe (Lucy runtime). Cross-platform except the iMessage leg, which
only runs under --send.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import traceback
from pathlib import Path
from typing import Dict, List, Optional

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.b2b_dispositions import capture as cap
from automations.gap_alerts import config as C
from automations.shared.tableau_patchright import OwnervilleBusy

# Only ever used when a caller hands post_slack no channel at all — the
# hardcoded offices' org room. A form-built destination always brings its own;
# see config.dest_channel for why it must never inherit this one.
SLACK_FALLBACK_CHANNEL = None   # set below, after config import resolves

# ONE CODEBASE, TWO CARDS. The same run happens on Lucy 1 (D2D, Raf's login)
# and Lucy 2 (B2B, Carlos's), each handling only the offices its login can
# reach — so each box publishes to its OWN Hub card, or the two would overwrite
# each other's pill and one of them would look like it never ran.
# The card id must slug-match the report id [[reference_hub_card_rendering_rules]].
_HUB_CARDS = {
    "Lucy 2": ("gap-alerts-b2b", "Knocks & Dispositions — B2B (Lucy 2)"),
}
HUB_CARD_ID, HUB_CARD_NAME = _HUB_CARDS.get(
    C.this_machine(), ("gap-alerts", "Knocks & Dispositions (self-serve)"))
SLACK_FALLBACK_CHANNEL = C.SLACK_HOURLY_CHANNEL
OUTPUT_DIR = Path(__file__).resolve().parents[2] / "output" / "gap_alerts"
PREVIEW_DM = False   # set by --preview-dm
RATES_OVERRIDE = None  # set by --rates: force the rate columns on for ONE run

# One alert after this many consecutive failed ticks, then a cooldown. A live
# outage would otherwise post an incident every tick all afternoon, and three
# ticks is ~30 minutes -- long enough to be a real outage and short enough that
# a dead ownerville session is caught the same hour.
FAIL_STREAK = 3
ALERT_COOLDOWN_HOURS = 2
FAIL_PATH = Path.home() / ".config" / "recruiting-report" / "gap_alerts_fails.json"
CORRECTIONS_CHANNEL = "C0BK5PRG259"  # #claudecorrections-and-requests
INCIDENT_KEY = "standalone-gap_alerts"  # what --working/--resolve-report gap_alerts find


def _log(msg: str) -> None:
    print("[gap-alerts] %s" % msg, flush=True)


# --- singleton lock ----------------------------------------------------------
def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return False
    return True


class Lock:
    """Skip this tick if the last one is still going. Waiting would just queue
    behind the next tick; there is another one in ten minutes."""

    def __init__(self, path: Optional[Path] = None):
        self.path = path or C.LOCK_PATH
        self.held = False

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            try:
                pid = int(self.path.read_text().strip() or 0)
            except (ValueError, OSError):
                pid = 0
            if pid and _pid_alive(pid):
                return self
            try:
                self.path.unlink()
            except OSError:
                pass
        self.path.write_text(str(os.getpid()))
        self.held = True
        return self

    def __exit__(self, *exc):
        if self.held:
            try:
                self.path.unlink()
            except OSError:
                pass


# --- state (hub pill only; the card itself is stateless) ---------------------
def _state() -> Dict:
    try:
        return json.loads(C.STATE_PATH.read_text())
    except (OSError, ValueError):
        return {}


def _save_state(data: Dict) -> None:
    C.STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = C.STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
    tmp.replace(C.STATE_PATH)


def _sent_too_recently(key: str):
    """Minutes since this office's last SENT card, or None if that was long
    enough ago (or never). See config.MIN_SEND_GAP_MINUTES for why."""
    stamp = (_state().get("_last_sent") or {}).get(key)
    if not stamp:
        return None
    try:
        age = (dt.datetime.now()
               - dt.datetime.fromisoformat(stamp)).total_seconds() / 60.0
    except ValueError:
        return None
    # A clock that went backwards (DST, an NTP correction) must not wedge the
    # alert shut for an hour — treat a negative age as "long enough ago".
    if age < 0 or age >= C.MIN_SEND_GAP_MINUTES:
        return None
    return age


def _mark_sent(key: str) -> None:
    data = _state()
    data.setdefault("_last_sent", {})[key] = dt.datetime.now().isoformat(
        timespec="seconds")
    _save_state(data)


def _previous_gap_names(key: str, day: dt.date):
    """(names, is_first_list_of_the_day).

    DAY-SCOPED on purpose. Two different bugs live here otherwise:
      * carrying yesterday's names into today would suppress the clock on
        someone who is dark again this morning — exactly the person to text;
      * treating the day's FIRST list as all-new marks all twenty at once,
        which is not a signal. The first list is the baseline; from then on the
        clock means what Raf asked it to mean, "this one just appeared".
    """
    rec = (_state().get("_gap_names") or {}).get(key) or {}
    if rec.get("day") != day.isoformat():
        return set(), True
    return set(rec.get("names") or []), False


def _remember_gap_names(key: str, day: dt.date, names) -> None:
    """Recorded only on a SEND. If a skipped tick updated this, the people who
    joined the list while we were quiet would never be marked."""
    data = _state()
    data.setdefault("_gap_names", {})[key] = {"day": day.isoformat(),
                                              "names": sorted(names)}
    _save_state(data)


def gap_header(cfg: Dict) -> str:
    """"15 minutes of gaps — Jay — AT&T".

    THREE reports share the ENERGY WELLS DOMINATION chat — Calvin's Energy
    Wells, Jay's Energy Wells and Jay's AT&T — and a bare "15 minutes of gaps"
    gave no way to tell whose names were on it (Megan 2026-08-30: "since it's 2
    ICDs can it read ... so we know who is who"). Office then campaign, matching
    how she wrote it.

    Raf sets neither field: his chat carries only his office, so naming it there
    would be noise.
    """
    bits = [cfg.get("label"), cfg.get("campaign_label")]
    return C.GAP_TEXT_HEADER + "".join(" — %s" % b for b in bits if b)


def _norm_rep(name) -> str:
    return " ".join(str(name or "").split()).strip().lower()


def _own_reps_only(cfg: Dict, gaps: List[Dict], rows: List[Dict]) -> List[Dict]:
    """Keep only gap rows for people who are ON THIS OFFICE'S BOARD.

    The gap list and the board are two separate pulls. The board pull
    impersonates per office; the gap pull walks every office in ONE session
    reusing a session-level token — and ownerville hands an impersonated
    session the SAME rqst as master, so nothing in the token says which office
    a fetch answered for. When an impersonation exit does not take, the next
    office reads the previous one's reps and nothing errors.

    That shipped on 2026-09-01: Calvin's seven reps went out in Raf's Alphalete
    Partners chat under Raf's header, next to a board image that was correctly
    Raf's. Someone in the chat asked "who are these?" — which is the only
    reason it was caught. The people in that room were being asked to chase
    reps who are not theirs.

    The board rows are the trustworthy half, so they are the check: a gap list
    for this office can only contain names the board carries. A total mismatch
    drops the section (the board still goes — it is the thing Raf asked for);
    a partial one drops the strays and says so.
    """
    if not gaps or not rows:
        return gaps
    board = {_norm_rep(r.get("Rep") or r.get("rep")) for r in rows}
    board.discard("")
    if not board:
        return gaps
    keep = [r for r in gaps if _norm_rep(r.get("name")) in board]
    if len(keep) == len(gaps):
        return gaps
    stray = [str(r.get("name") or "").strip() for r in gaps
             if _norm_rep(r.get("name")) not in board]
    if not keep:
        _log("  gap list DROPPED — none of its %d rep(s) are on %s's board "
             "(%s). Another office's numbers reached this pull; the board is "
             "unaffected and still goes."
             % (len(gaps), cfg["key"], ", ".join(stray[:6])))
        return []
    _log("  gap list: dropped %d rep(s) not on %s's board (%s)"
         % (len(stray), cfg["key"], ", ".join(stray[:6])))
    return keep


# Where each host's sale times are kept (shared.gap_clock): the sales board
# sweep's room, and Raf's ECO relay's.
SALE_ROOMS = {"rafael": ("ao-board", "raf")}


def gap_text(gaps: List[Dict], previous: set, first_of_day: bool = False,
             header: str = "", room: str = "", remember: bool = True):
    """The message Raf asked for, and the set of names on it.

    LONGEST GAP FIRST (Megan, 2026-08-28). Raf's Loom listed his mock-up
    alphabetically, but read back it is a to-text list and the person who has
    been dark 190 minutes belongs at the top, not under everyone whose name
    starts with A. The clock still marks who just appeared; the ordering says
    who is worst. Ties break alphabetically so the list is stable between
    ticks and does not shuffle for no reason.

    Returns (text, names); text is "" when nobody is over, so a quiet stretch
    sends no list at all rather than a header with nothing under it.
    """
    lines, names = [], []
    for r in sorted(gaps, key=lambda r: (-cap._int(r.get("minutesSinceLastKnock")),
                                         (r.get("name") or "").strip().lower())):
        name = (r.get("name") or "").strip()
        if not name:
            continue
        names.append(name)
        mins = cap._int(r.get("minutesSinceLastKnock"))
        new = not first_of_day and name not in previous
        mark = (" " + C.GAP_NEW_EMOJI) if new else ""
        # "min", not "minutes" (Megan 2026-08-31: "so it's shorter on the
        # text") — twenty of these stack up on a phone.
        shown = name
        if room:
            # ONE REP'S RUNNING JOKE, every Nth time this list names him
            # (Megan 2026-10-27, shared.rep_asides). The name stays; the tag
            # follows it. Only the rooms in that table ever change.
            from automations.shared import rep_asides as _RA
            _rule = _RA.due(room, name, remember=remember)
            if _rule:
                shown = _RA.tag_name(name, name, _rule["tag"])
        lines.append("%s - %d min%s" % (shown, mins, mark))
    if not lines:
        return "", []
    return (header or C.GAP_TEXT_HEADER) + "\n\n" + "\n".join(lines), names


def _past_stop(dest: Dict, cfg: Optional[Dict] = None,
               now: Optional[dt.datetime] = None) -> bool:
    """Has this destination's own stop time for today passed? `sat_stop`
    ("17:30") caps Saturdays; `stop` caps every day. Read on the office's
    clock. No stop set = never past it."""
    local = C.office_now(cfg or {}, now)
    from automations.shared.day_override import weekday as _wd
    key = "sat_stop" if _wd(local) == 5 else "stop"
    text = str(dest.get(key) or dest.get("stop") or "").strip()
    if not text:
        return False
    try:
        h, m = [int(x) for x in text.split(":")[:2]]
    except ValueError:
        return False
    return (local.hour, local.minute) > (h, m)


def _before_start(dest: Dict, cfg: Optional[Dict] = None,
                  now: Optional[dt.datetime] = None) -> bool:
    """Is it still before this destination's own `start` ("14:00") today, on
    the office's clock? No start set = never before it. The mirror of
    _past_stop (Carlos 2026-09-29: his fiber board "starting at 2")."""
    local = C.office_now(cfg or {}, now)
    from automations.shared.day_override import weekday as _wd
    key = "sat_start" if _wd(local) == 5 else "start"
    text = str(dest.get(key) or dest.get("start") or "").strip()
    if not text:
        return False
    try:
        h, m = [int(x) for x in text.split(":")[:2]]
    except ValueError:
        return False
    return (local.hour, local.minute) < (h, m)


def _guest_window_open(cfg: Dict, now: Optional[dt.datetime] = None) -> bool:
    """Is any GUEST room of this office inside its own start/stop right now?
    A guest's hours can open before the host's (Carlos's crew at 10:30 on a
    Saturday, Raf's own window at 10:45), so a tick may run the office for the
    guests alone -- the host's rooms still answer to the host's window."""
    if now is None:
        now = dt.datetime.now()
    for dests in C.guest_destinations(cfg).values():
        for d in dests:
            if not _before_start(d, cfg, now) and not _past_stop(d, cfg, now):
                return True
    return False


def _dest_due(dest: Dict, now: Optional[dt.datetime] = None,
              cfg: Optional[Dict] = None) -> bool:
    """Is THIS destination owed a board on this tick?

    Cadence lives on the destination, not the office: one office can want its
    owners' chat every 15 minutes and its rep channel once an hour.

    Anchored to the QUARTER HOUR for the same reason _cadence_due is — the tick
    fires at :00 but Python reads the clock a minute or two later.

    FIXED TIMES (cadence 0) are matched against the OFFICE'S OWN clock, the way
    knocks_intraday fires Cody's three slots: a 2 PM "first knocks" board is
    about 2 PM where the reps are, not 2 PM in Texas.
    """
    now = now or dt.datetime.now()
    slots = C.dest_slots(dest)
    if slots and C.dest_catch_up(dest):
        # A SLOT THAT MAY ARRIVE LATE (`catch_up_min`). Owed from the slot
        # until catch_up_min after it, once: the stamp _mark_dest_anchors
        # writes for it ends the debt. Lala's 9 PM email, 2026-12-01: the 9:00
        # tick was SKIPPED (second_round_contacts held the ownerville
        # session), 9:05 on logged "nothing due", and she got no night mail.
        cur = _slot_catch_up_anchor(dest, cfg, now)
        return cur is not None and cur != _last_dest_anchor(cfg, dest)
    if slots:
        # FIXED TIMES ARE NOT STAGGERED. "First Knocks 2:00 PM" means 2:00,
        # not 2:05 — the moment is the point of the board.
        local = C.office_now(cfg or {}, now)
        anchor = "%02d:%02d" % (local.hour,
                                local.minute - (local.minute % C.WAKE_MINUTES))
        return anchor in slots
    cadence = C.dest_cadence(dest)
    if cadence <= 0:                    # slots mode with no usable slot left
        return False
    # DUE = THIS DESTINATION'S CURRENT ANCHOR IS ONE WE HAVE NOT SENT FOR.
    #
    # This used to be `(anchor - offset) % cadence == 0` — a pure clock test
    # with no memory. On the anchor tick: due. One minute later: not due, even
    # if the anchor tick never sent anything. So ANY tick lost on the anchor
    # cost a whole cadence period of silence, and the tick has three ordinary
    # ways to be lost: the ownerville lock (another run held it past the 120s
    # budget), the pid lock (the previous pass overran), or a pull failure.
    #
    # 2026-09-03 is what it looks like: Raf's board went out at 8:02, the 8:15
    # tick was SKIPPED because the due_diligence bot held the session, and 8:20
    # and 8:21 then logged "nothing due" — because they were not anchors. The
    # next board he could possibly get was 8:30. Half an hour of nothing, from
    # ONE missed tick, on a report that says every fifteen minutes.
    #
    # Comparing anchors instead of clock-matching keeps the exact cadence and
    # the stagger — a destination still gets one board per anchor, never two,
    # and MIN_SEND_GAP_MINUTES still guards the back-to-back case — while the
    # next wake after a lost tick picks the missed anchor up.
    cur = _dest_anchor(dest, cfg, now)
    if cur is None:
        return False
    return cur != _last_dest_anchor(cfg, dest)


def _dest_anchor(dest: Dict, cfg: Optional[Dict], now: dt.datetime):
    """The most recent anchor at or before `now` for this destination, as
    'YYYY-MM-DDTHH:MM'. None for fixed-slot destinations, which are moments
    rather than intervals and must never be caught up late — a board stamped
    "First Knocks 2:00 PM" arriving at 3:10 is not the thing that was asked for.
    """
    if C.dest_slots(dest) and C.dest_catch_up(dest):
        return _slot_catch_up_anchor(dest, cfg, now)
    cadence = C.dest_cadence(dest)
    if cadence <= 0:
        return None
    # Staggered: the office keeps its exact spacing, on its own offset, so
    # twenty offices do not all land on :00. See config.office_offset.
    #
    # PER DESTINATION, not per office (config.dest_offset): two rooms of the
    # same office on the same cadence would otherwise share the office's one
    # offset and fire on the same anchors — the same board twice, which is the
    # double-ping Raf's Partners/A-Team pair had. `offset_min` on the row moves
    # one of them onto the other half of the hour.
    base = now.replace(second=0, microsecond=0)
    mins = base.hour * 60 + base.minute
    a = mins - (mins % C.WAKE_MINUTES)
    a -= (a - C.dest_offset(dest, cfg or {})) % cadence
    at = base.replace(hour=0, minute=0) + dt.timedelta(minutes=a)
    return at.strftime("%Y-%m-%dT%H:%M")


def _slot_catch_up_anchor(dest: Dict, cfg: Optional[Dict],
                          now: dt.datetime) -> Optional[str]:
    """For a fixed-slot destination WITH `catch_up_min`: the latest slot today
    (office clock) whose catch-up window holds `now`, as 'YYYY-MM-DDTHH:MM'.
    None outside every window. Opt-in per destination: an end-of-day email is
    still worth having at 9:20, a "First Knocks 2:00 PM" board at 3:10 is not
    (see _dest_anchor)."""
    local = C.office_now(cfg or {}, now).replace(second=0, microsecond=0)
    width = dt.timedelta(minutes=C.dest_catch_up(dest))
    best = None
    for t in C.dest_slots(dest):
        h, m = [int(x) for x in t.split(":")]
        at = local.replace(hour=h, minute=m)
        if at <= local < at + width and (best is None or at > best):
            best = at
    return best.strftime("%Y-%m-%dT%H:%M") if best else None


def _board_key(cfg: Optional[Dict], dest: Dict) -> str:
    return "%s|board|%s" % ((cfg or {}).get("key", "?"), C.dest_label(dest))


def _board_due(cfg: Optional[Dict], dest: Dict, now: dt.datetime) -> bool:
    """Does the PICTURE go to this room on this tick? A room with
    `board_every_min` (Carlos 2026-09-29: fiber gaps every 15, board every
    60) gets the board once per that anchor and the typed list on every
    tick in between. No `board_every_min` = the board every time it is due."""
    every = int(dest.get("board_every_min") or 0)
    if every <= 0:
        return True
    cur = _dest_anchor(dict(dest, cadence_min=every), cfg, now)
    return (_state().get("_last_board_anchor") or {}).get(_board_key(cfg, dest)) != cur


def _mark_board(cfg: Dict, dest: Dict, now: dt.datetime) -> None:
    every = int(dest.get("board_every_min") or 0)
    if every <= 0:
        return
    data = _state()
    data.setdefault("_last_board_anchor", {})[_board_key(cfg, dest)] = \
        _dest_anchor(dict(dest, cadence_min=every), cfg, now)
    _save_state(data)


def _last_dest_anchor(cfg: Optional[Dict], dest: Dict):
    key = "%s|%s" % ((cfg or {}).get("key", "?"), C.dest_label(dest))
    return (_state().get("_last_anchor") or {}).get(key)


def _mark_dest_anchors(cfg: Dict, dests: List[Dict], now: dt.datetime) -> None:
    """Record the anchor each delivered destination was just sent for.

    Stamped ONLY for destinations a route actually took, for the same reason
    _mark_sent is: a failed send must leave the board still owed, or the next
    wake would decide it had already gone out.
    """
    if not dests:
        return
    data = _state()
    slot = data.setdefault("_last_anchor", {})
    for d in dests:
        cur = _dest_anchor(d, cfg, now)
        if cur:
            slot["%s|%s" % (cfg.get("key", "?"), C.dest_label(d))] = cur
    _save_state(data)


def _wrong_account(plan: List, boards: Dict) -> bool:
    """Does this box look like it is logged into the WRONG OwnerVille account?

    The signature, watched live on 2026-09-01: EVERY office we meant to
    impersonate comes back "not found in ownerville", because the account we
    are on has a different Office Access list. On the right account they
    resolve; on the wrong one none of them do.

    This matters far beyond the missing boards. The MASTER office is whoever is
    logged in — `is_master_office` compares the name in config, not the session
    — so on the wrong account that office's board is pulled from a stranger's
    numbers and labelled with our owner's name. Silence is the good outcome;
    sending is the bad one. So when this fires the whole tick is abandoned,
    master office included.

    Needs at least two DISTINCT OwnerVille NAMES to call it, not two office
    rows. Jay Turnage is two offices — jay_att and jay_ew — under ONE name, so
    a tick whose only impersonation targets are his two is one person's alias
    problem, not a session problem. Counting rows instead of names made this
    guard suppress Raf's board on 2026-09-01 minutes after it shipped, which is
    exactly the harm it was written to prevent, pointed the wrong way.
    """
    # entry[0] is the cfg whatever else the tick tacked on (due rooms, guest
    # rooms) — index, don't unpack, the way _drop_duplicate_offices does.
    imp = [e[0] for e in plan if e[0].get("ov") == "impersonate"]
    missed_names = set()
    for cfg in imp:
        err = boards.get(cfg["key"], ([], [], None))[2]
        if err is None:
            return False          # one resolved, so the session is fine
        if "not found" in str(err).lower():
            missed_names.add((cfg.get("name") or cfg["key"]).strip().lower())
        else:
            return False          # a timeout is not a wrong-account signal
    return len(missed_names) >= 2


def _intraday_covers(dest: Dict, cfg: Optional[Dict] = None,
                     now: Optional[dt.datetime] = None) -> bool:
    """Is knocks_intraday ALREADY posting this exact board to this exact Slack
    channel at this exact moment?

    It posts End of Day (9 PM) to every enrolled office's channel and First
    Knocks / Money Lap to Cody's, on the office's own clock — the same board,
    from the same pull, drawn by the same renderer. An office that enrolls here
    for a 9 PM Slack post and is already on that roster would get two identical
    images seconds apart, which reads as a broken alert rather than a thorough
    one (Megan 2026-09-01: "they should only get 1").

    iMessage and email are never covered: knocks_intraday only posts to Slack.

    Best-effort — if the roster can't be read we send. A duplicate is annoying;
    a board that silently stops arriving is the failure that matters.
    """
    if dest.get("kind") != "slack":
        return False
    channel = C.dest_channel(dest)
    if not channel:
        return False
    try:
        from automations.knocks_intraday import roster as _ros
        from automations.knocks_intraday.schedule import SLOTS
    except Exception:  # noqa: BLE001
        return False
    local = C.office_now(cfg or {}, now or dt.datetime.now())
    anchor = (local.hour, local.minute - (local.minute % C.TICK_MINUTES))
    slot = next((s for s in SLOTS if (s.hour, s.minute) == anchor), None)
    if slot is None:
        return False
    try:
        return channel in {o.channel_id for o in _ros.enrolled(slot.key)}
    except Exception:  # noqa: BLE001
        return False


def _cadence_due(cfg: Dict, now: Optional[dt.datetime] = None) -> bool:
    """Is THIS office owed a board on this tick?

    The wrapper wakes Python on the quarter hour and every office used to be
    sent on every wake. The sign-up form asks owners to pick 15 / 30 / 60
    minutes (Raf's question 4), so an office at 30 takes :00 and :30 and an
    office at 60 takes :00 only.

    Anchored to the QUARTER HOUR, not to the raw clock minute: a tick fires at
    :00 but Python reads the clock a minute or two later once the wrapper's
    gate and the imports are done, and `now.minute % 30` would then be 1 and
    the office would never be due at all.
    """
    now = now or dt.datetime.now()
    cadence = C.cadence_for(cfg)
    anchor = now.minute - (now.minute % C.TICK_MINUTES)
    return (anchor % cadence) == 0


# --- the day's Slack thread ---------------------------------------------------
# Megan's Loom, 2026-09-20: *"can we do ONE post that's called Knocks and
# Dispositions... it only needs to tag them one time, on the first post... and
# then it just creates the thread, so the rep keeps getting the notification
# and can see it on the thread, versus the chat being filled up."*
#
# Raf's Slack destination fires every 30 minutes, so a weekday used to put ~17
# separate boards in #alphalete-lvl1-chat and a Saturday ~19. Now the FIRST
# board of the day posts a parent that names the report and @-tags every
# non-terminated leader on the sales board, and every later board of that day
# is a REPLY to it. The channel gains one message a day; the people tagged in
# the parent follow the thread and are notified on every reply.
#
# DAY-SCOPED, keyed by office AND channel: two offices posting into one room
# must not share a thread, and tomorrow must start a fresh one (the tag list is
# re-read then, so a rep terminated today is not tagged tomorrow).
def _thread_state_key(cfg: Dict, channel: str) -> str:
    return "%s|%s" % (cfg.get("key", "?"), channel)


def _leader_tag_line(cfg: Dict, day: dt.date) -> str:
    """The mention block for today's parent post, or "" if this office does not
    tag (or the board could not be read).

    NEVER FATAL. A sales board that moved a column is a reason to post an
    untagged parent, not a reason to drop the day's boards entirely — the board
    images are the report, the tags are the delivery.
    """
    if not cfg.get("leader_tags"):
        return ""
    try:
        from automations.gap_alerts import leaders as L
        from automations.shared import slack_metrics_post as smp
        found, tab = L.read_leaders(day, logfn=_log)
        if not found:
            _log("  no leaders on %r — parent posts untagged" % tab)
            return ""
        ids, missing = L.resolve_tags([l.name for l in found],
                                      client=smp._client(), logfn=_log)
        _log("  tagging %d of %d leader(s) off %r%s"
             % (len(ids), len(found), tab,
                ("; no Slack account for " + ", ".join(missing)) if missing else ""))
        return L.tag_line(ids, missing)
    except Exception as e:  # noqa: BLE001
        _log("  leader tags skipped (%s: %s) — the parent posts untagged"
             % (type(e).__name__, str(e)[:160]))
        return ""


def _parent_text(tag_line: str = "") -> str:
    """The day's header post: the report name and what the board is ranked by,
    said ONCE for the day — and NOTHING ELSE.

    THE TAGS GO IN THE THREAD, NOT UNDER THE TITLE (Raf 2026-09-21: "can we make
    the names in the thread please. I don't like this look... I'll always want
    a clean look on postings and everything inside of threads"). Thirty-odd
    @-mentions under the title turned the channel's view of the post into a
    wall of blue names. The tag line is now the thread's first reply —
    `_daily_thread_ts` posts it there. `tag_line` is accepted and ignored so
    nothing that still passes one puts the wall back.

    NO CLOCK. This message is written at the day's first board — 1:30pm on a
    weekday, 10:45am on a Saturday — and is still at the top of the thread at
    10pm. The time belongs on the replies, one per board.
    """
    return "*%s · ranked by total knocks*" % C.CARD_TITLE.title()


def _daily_thread_ts(cfg: Dict, channel: str, day: dt.date,
                     dry_run: bool = True) -> str:
    """The ts of today's parent post in `channel`, creating it if today has none.

    Returns "" when there is no thread to post into — a dry run, or a parent
    that failed to post. The caller then posts the board at channel level, which
    is the OLD behaviour: a thread is how the room prefers to read this, but a
    board that does not arrive at all is the failure that matters.
    """
    key = _thread_state_key(cfg, channel)
    data = _state()
    rec = (data.get("_slack_thread") or {}).get(key) or {}
    if rec.get("day") == day.isoformat() and rec.get("ts"):
        return rec["ts"]

    # Resolution runs on a dry run too — it is read-only, and it is the half
    # most likely to be wrong (a renamed board column, a leader with no Slack
    # account). A preview that skipped it would prove nothing.
    line = _leader_tag_line(cfg, day)
    text = _parent_text()
    if dry_run:
        _log("  SLACK (preview) would open today's thread in %s: %s%s"
             % (channel, text,
                " — then tag %d leader(s) in its first reply"
                % line.count("<@") if line else ""))
        return ""
    try:
        from automations.shared import slack_metrics_post as smp
        client = smp._client()
        resp = client.chat_postMessage(channel=channel, text=text)
        ts = resp["ts"]
    except Exception as e:  # noqa: BLE001
        _log("  could not open today's thread in %s (%s: %s) — posting the "
             "board at channel level" % (channel, type(e).__name__, str(e)[:160]))
        return ""
    if line:
        # First reply, before any board. A tag line that fails costs the day
        # its pings, never its boards — the thread is already open.
        try:
            client.chat_postMessage(channel=channel, thread_ts=ts, text=line)
        except Exception as e:  # noqa: BLE001
            _log("  the thread opened but its tag line failed (%s: %s)"
                 % (type(e).__name__, str(e)[:160]))
    data = _state()
    data.setdefault("_slack_thread", {})[key] = {"day": day.isoformat(), "ts": ts}
    _save_state(data)
    _log("  opened today's thread in %s (ts %s)" % (channel, ts))
    return ts


# The old _slack_due/_mark_slack_sent pair is gone: "once this clock hour" was
# how the single hourly Slack post avoided drifting later across the day, and a
# destination's own cadence anchored to the quarter hour says the same thing
# without a second piece of state to keep in sync.
def post_slack(cfg: Dict, png: Path, slot: str, day: dt.date,
               channel: str = "", dry_run: bool = True,
               thread_ts: str = "") -> Dict:
    """Put the board in #alphalete-lvl1-chat, once an hour (Raf 2026-08-29).

    The board only — not the gap list. The gap list is a to-text list for the
    handful of people who chase reps; a channel of reps reading a leaderboard
    has no use for who is 20 minutes dark, and posting it would put every rep's
    quiet stretch in front of everyone.

    WHERE THE TIME GOES depends on whether there is a thread (Megan
    2026-09-20). The day's PARENT is written once and carries no clock —
    "Knocks & Dispositions · ranked by total knocks" — and each reply under it
    is labelled with its own time, which is what tells 5:00 PM's board from
    5:30 PM's in a thread of twenty near-identical images. Without a thread the
    caption stays what it always was, minus the time the board's own title band
    already carries.
    """
    who = cfg.get("label") or cfg["name"].split()[0]
    comment = ("*%s*" % slot if thread_ts
               else "*%s  ·  ranked by total knocks*" % C.CARD_TITLE.title())
    # Per-office channel: the module default is #alphalete-lvl1-chat, which is
    # RAF'S org's room. An office that enrolled through the sign-up form brings
    # its own channel, and inheriting the default would post its numbers in
    # front of another org.
    channel = (channel or "").strip() or SLACK_FALLBACK_CHANNEL
    if dry_run:
        return {"dry_run": True, "channel": channel, "thread_ts": thread_ts,
                "comment": comment, "file": png.name}
    from automations.shared import slack_metrics_post as smp
    kwargs = {"file_uploads": [{"file": str(png), "filename": png.name}],
              "channel": channel}
    if comment:
        kwargs["initial_comment"] = comment
    if thread_ts:
        # No reply_broadcast: putting the board back in the channel would undo
        # the whole point of the thread.
        kwargs["thread_ts"] = thread_ts
    smp._client().files_upload_v2(**kwargs)
    return {"channel": channel, "file": png.name, "thread_ts": thread_ts,
            "ok": True}


def _publish_hub_once(day: dt.date) -> None:
    """The first good tick of the day paints the card; every later tick stays
    quiet. A green pill repainted all afternoon would say nothing.
    [[feedback_launchd_reports_must_publish]]"""
    data = _state()
    key = day.isoformat()
    if (data.get("_hub") or {}).get(key):
        return
    try:
        from automations.shared import hub_activity
        # ONLY A ROW THAT LANDED COUNTS (2026-10-26). log_completed swallows
        # every error and answers False, and this used to mark the day done
        # regardless — one Sheets blip on the first good tick meant no Hub row
        # all day, and the didn't-run watcher posted "Knocks & Dispositions —
        # didn't run today" over 100+ clean ticks. A False now leaves the day
        # unmarked, so the next good tick tries again.
        if not hub_activity.log_completed(HUB_CARD_ID, HUB_CARD_NAME,
                                          status="success"):
            _log("hub publish did not land — next good tick retries")
            return
        data.setdefault("_hub", {})[key] = True
        _save_state(data)
    except Exception as e:  # noqa: BLE001 — the Hub row must never fail a tick
        _log("hub publish skipped: %s: %s" % (type(e).__name__, str(e)[:120]))


# --- failure streak ----------------------------------------------------------
def _fails() -> Dict:
    try:
        return json.loads(FAIL_PATH.read_text())
    except (OSError, ValueError):
        return {}


def _write_fails(data: Dict) -> None:
    try:
        FAIL_PATH.parent.mkdir(parents=True, exist_ok=True)
        FAIL_PATH.write_text(json.dumps(data, indent=1))
    except OSError:
        pass


def _record_failure(err: str, *, dry_run: bool) -> None:
    """Count it, and speak once the streak says this is not a blip.

    A five-minute job that dies quietly is the worst kind: the room simply
    stops getting cards and reads that as "nobody has a gap".
    """
    data = _fails()
    data["streak"] = int(data.get("streak", 0)) + 1
    data["last_error"] = err[:400]
    data["last_at"] = dt.datetime.now().isoformat(timespec="seconds")
    streak = data["streak"]
    _log("failure #%d: %s" % (streak, err[:200]))

    should_alert = streak >= FAIL_STREAK
    last_alert = data.get("alerted_at")
    if should_alert and last_alert:
        try:
            age = (dt.datetime.now()
                   - dt.datetime.fromisoformat(last_alert)).total_seconds() / 3600.0
            if age < ALERT_COOLDOWN_HOURS:
                should_alert = False
        except ValueError:
            pass

    if should_alert and not dry_run:
        try:
            # Through the incident system, like every other report (2026-10-21:
            # the hand-rolled post this replaced had no incident key, so nothing
            # could mark it :pending: and it never got its ✅ — the 10/20 post
            # sat open after the room was getting cards again). The marker line
            # lets `incident_thread --working/--resolve-report gap_alerts` find
            # it, and _clear_failures closes it on the first clean tick.
            title = ("Rep Gap Alerts has failed %d ticks in a row — the "
                     "Knocking chat is not getting gap cards." % streak)
            posted = None
            try:
                from automations.shared import incident_thread as inc
                posted = inc.open_or_followup(
                    key=INCIDENT_KEY, title=title,
                    body=["*What it means:* no gap cards are reaching the "
                          "Knocking chat until this clears."],
                    details=["```\n%s\n```" % err[:1500],
                             "Re-run once the cause is clear: "
                             "`lucy rerun gap_alerts`"],
                    followup=[title], label="*Rep Gap Alerts*",
                    channel=CORRECTIONS_CHANNEL)
            except Exception as e:  # noqa: BLE001
                _log("incident post failed (%s) — posting plain" % type(e).__name__)
            if posted is None:
                # One emoji-free line in the channel, the detail in the thread —
                # the house format for #claudecorrections.
                from automations.shared import slack_metrics_post as smp
                client = smp._client()
                resp = client.chat_postMessage(
                    channel=CORRECTIONS_CHANNEL, text=title)
                client.chat_postMessage(
                    channel=CORRECTIONS_CHANNEL, thread_ts=resp["ts"],
                    text=("```\n%s\n```\nRe-run once the cause is clear:\n"
                          "`lucy rerun gap_alerts`" % err[:1500]))
            data["alerted_at"] = dt.datetime.now().isoformat(timespec="seconds")
        except Exception as e:  # noqa: BLE001 — an alert must never crash a tick
            _log("alert failed: %s: %s" % (type(e).__name__, str(e)[:120]))

    _write_fails(data)


def _clear_failures(*, dry_run: bool = False) -> None:
    data = _fails()
    if data.get("streak"):
        _log("recovered after %d failed tick(s)" % data["streak"])
        _write_fails({"streak": 0,
                      "recovered_at": dt.datetime.now().isoformat(timespec="seconds")})
    # Free when nothing is open (a local index read), so safe on every tick.
    try:
        from automations.shared import incident_thread as inc
        inc.resolve_if_open(INCIDENT_KEY,
                            what="*Rep Gap Alerts* is sending gap cards again",
                            channel=CORRECTIONS_CHANNEL, dry_run=dry_run)
    except Exception as e:  # noqa: BLE001 — closing an alert must never break a tick
        _log("incident close failed: %s: %s" % (type(e).__name__, str(e)[:120]))


# --- the pull ----------------------------------------------------------------
def _pin_campaign(page, rqst: str, campaign_id: str) -> None:
    """Sticky-campaign guard. TeleMapper pages are scoped to whatever campaign
    the session last had selected -- by ANY job on this box -- so every tick
    re-pins it. Best-effort, same as the knocks and WKD pulls."""
    if not campaign_id:
        return
    try:
        page.goto("https://v2.ownerville.com/index.cfm?p=%d&rqst=%s"
                  "&invD2DClientId=%s" % (C.PAGE_TIME_TRACKER, rqst, campaign_id),
                  wait_until="networkidle", timeout=45000)
        page.wait_for_timeout(800)
    except Exception as e:  # noqa: BLE001
        _log("  campaign pin failed (%s) — continuing on the session's current "
             "campaign" % type(e).__name__)


def titled(src: Path, title: str, out: Path) -> Path:
    """Prepend a title bar whose text actually FITS the image.

    cap.add_title_header draws at a fixed 30px and never measures, so on a
    narrow panel the title runs off the right edge — Raf's PDF showed
    "TODAY'S ACTIVITY — 6" with the time sliced off (Megan, 2026-08-27). Here
    the font steps down until the text fits, and the bar grows or shrinks with
    it, so the header scales to the panel instead of the panel having to be
    wide enough for the header.
    """
    from PIL import Image, ImageDraw
    im = Image.open(src).convert("RGB")
    W = im.width
    pad = max(12, W // 60)
    size = max(11, min(34, W // 22))
    f = cap._stitch_font(size)
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    while size > 11:
        f = cap._stitch_font(size)
        if probe.textlength(title, font=f) <= W - pad * 2:
            break
        size -= 1
    bar = int(size * 1.9)
    canvas = Image.new("RGB", (W, bar + 8 + im.height), (255, 255, 255))
    d = ImageDraw.Draw(canvas)
    d.rectangle([0, 0, W, bar], fill=(32, 41, 57))
    d.text((pad, (bar - size) // 2 - 2), title, font=f, fill=(255, 255, 255))
    canvas.paste(im, (0, bar + 8))
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out)
    return out


def _blank_rows(im, margin: int = 6):
    """y -> True where a horizontal scanline is entirely background.

    Both panels draw their rows as light boxes separated by a band of near-white
    page. Those bands are the only safe place to cut, so find them by asking a
    much simpler question than "where are the rows": is this whole scanline
    light? Ignores a few pixels at each edge, where a panel border runs the full
    height and would otherwise make every line look non-blank.
    """
    g = im.convert("L")
    w, h = g.size
    px = g.load()
    x0, x1 = margin, max(margin + 1, w - margin)
    step = max(1, (x1 - x0) // 160)          # sample, don't read every pixel
    xs = list(range(x0, x1, step))
    # A FRACTION, not "every pixel is light". The real OwnerVille panel has a
    # container border and a scrollbar track running its full height, so an
    # all-or-nothing test finds NO blank row anywhere and every cut falls back
    # to a hard slice — which is exactly the severed-and-repeated row Raf saw.
    # Allowing a couple of dark samples ignores those verticals while still
    # rejecting any line that touches a name, a time or a count pill.
    allow = max(1, len(xs) // 50)            # ~2% of the width may be dark
    out = bytearray(h)
    for y in range(h):
        dark = 0
        for x in xs:
            if px[x, y] < 232:               # text, border, avatar or pill
                dark += 1
                if dark > allow:
                    break
        out[y] = 1 if dark <= allow else 0
    return out


def _bands(blank, lo: int, hi: int):
    """[(top, bottom, thickness)] for every run of blank scanlines in [lo, hi)."""
    out, y = [], max(0, lo)
    hi = min(hi, len(blank))
    while y < hi:
        if blank[y]:
            top = y
            while y + 1 < hi and blank[y + 1]:
                y += 1
            out.append((top, y, y - top + 1))
        y += 1
    return out


def _cut_at_row_boundary(blank, target: int, reach: int):
    """Cut through the THICKEST blank band at or above `target`.

    Thickest, not nearest, and that distinction is the whole fix. A row is not
    solid: there is white space above and below the text INSIDE each row too,
    so "nearest blank line" happily cuts through the middle of a rep and leaves
    a half-drawn row — which is what Raf saw. The gap BETWEEN two rows is the
    thickest blank run in any neighbourhood, so picking by thickness lands
    between reps instead of inside one.

    Returns (y, thickness); thickness 0 means nothing usable was found and the
    caller should fall back to a hard cut.
    """
    bands = _bands(blank, target - reach, target + 1)
    if not bands:
        return target, 0
    top, bottom, thick = max(bands, key=lambda b: (b[2], b[0]))
    return (top + bottom) // 2, thick


def _pages_for(im, max_aspect: float, overlap: int = 0):
    """Slice one tall panel into page-sized pieces, cutting BETWEEN rows.

    The first version cut at a fixed height and overlapped the pieces so a
    severed row still appeared whole on the next page. It worked, and it looked
    broken: Raf's PDF showed a half-drawn "Rep 13" dangling off one page and
    the same rep repeated at the top of the next (Megan, 2026-08-27).

    So the cut now snaps UP to the gap between two rows, and there is no
    overlap at all — nothing is severed, so nothing needs repeating.
    """
    if im.height <= im.width * max_aspect:
        return [im]
    page_h = int(im.width * max_aspect)
    blank = _blank_rows(im)
    reach = max(40, page_h // 3)     # how far up we will hunt for a clean gap
    out, top, cuts = [], 0, []
    while top < im.height:
        if top + page_h >= im.height:
            out.append(im.crop((0, top, im.width, im.height)))
            break
        cut, thick = _cut_at_row_boundary(blank, top + page_h, reach)
        if cut <= top + 20:          # nothing usable — hard cut, ugly but safe
            cut, thick = top + page_h, 0
        cuts.append(thick)
        out.append(im.crop((0, top, im.width, cut)))
        top = cut
    if cuts:
        # Visible in the run log so a bad split can be diagnosed without
        # fetching the PNG off the runner. A 0 means that page break had to be
        # cut blind, which is the only way a row gets severed now.
        _log("  sliced into %d page(s); gap found at each break: %s px"
             % (len(out), ", ".join(str(c) for c in cuts)))
    return out


def to_pdf(panel_paths, out_pdf: Path) -> Path:
    """Turn the panels into a multi-page PDF, one panel after another.

    WHY A PDF AT ALL: Messages renders a tall narrow image inline as a sliver
    you cannot read (Raf, 2026-08-27). A PDF opens full-screen and zooms.

    WHY SLICED: a single 700x2900 page would open zoomed-to-fit and be just as
    unreadable — it would only move the squinting from Messages into Preview.

    TWO THINGS COPIED FROM owner_chat_texts.pdf_build, which has been sending
    Raf a tracker PDF every morning since 2026-08-23 — both learned the hard
    way there, and both would bite exactly the same way here:

    * **PyMuPDF, not PIL.** PIL's PDF writer re-encodes every page through its
      JPEG codec — lossy, on an image whose entire value is small text and
      colour-coded count badges — and not every Pillow build even carries that
      codec (Megan's laptop does not). fitz embeds the PNGs losslessly.
    * **EVERY page gets the SAME width.** PDF viewers pick one zoom for the
      whole document and fit the WIDEST page, so mixing the roster screenshot's
      width with the narrower gap card would shrink the gap card to a fraction
      of the screen. Raf's exact complaint about the other PDF was "pretty
      zoomed out"; this is what caused it.
    """
    import fitz
    from PIL import Image

    PAGE_W = 800.0
    tmp_dir = out_pdf.parent / "_pdf_pages"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    slices = []
    for i, p in enumerate(panel_paths):
        p = Path(p)
        if not p.exists():
            continue
        im = Image.open(p).convert("RGB")
        for j, piece in enumerate(_pages_for(im, C.PDF_MAX_ASPECT)):
            sp = tmp_dir / ("page_%02d_%02d.png" % (i, j))
            piece.save(sp)          # PNG all the way to fitz — never re-encoded
            slices.append(sp)
    if not slices:
        raise RuntimeError("no panels to put in the PDF")

    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    for sp in slices:
        pix = fitz.Pixmap(str(sp))
        page = doc.new_page(width=PAGE_W,
                            height=PAGE_W * pix.height / pix.width)
        page.insert_image(page.rect, pixmap=pix)
        pix = None
    doc.save(str(out_pdf), deflate=True)
    doc.close()
    return out_pdf


def _exit_imp_always(page) -> None:
    """Leave any impersonation, ignoring failure — a best-effort reset."""
    try:
        from automations.focus_office_att.run_all_owners import _exit_impersonation
        _exit_impersonation(page)
    except Exception:  # noqa: BLE001 — the assertions below are the real guard
        pass


def _assert_master(page, cfg: Dict) -> None:
    """Raise unless the session really is on the master office.

    The master path does not impersonate: it publishes whatever office the
    session is on, under this office's name. That is how Raf's chat got
    Calvin's reps on 2026-09-01 — nothing in the token or the response says
    which office answered, so the only signal is the page's own header.
    """
    from automations.rashad_metrics.knocks_pull import (
        MASTER_OFFICE_ID, logged_in_office)
    head, office_id = logged_in_office(page)
    if office_id and office_id != MASTER_OFFICE_ID:
        raise RuntimeError(
            "gap pull for %r is on office %s, not the master office %s — "
            "another office's session is still active. Header: %r"
            % (cfg.get("key"), office_id, MASTER_OFFICE_ID, head[:100]))


def gap_rows_many(offices: List[Dict], day: dt.date) -> Dict:
    """The gap list for EVERY due office, in ONE ownerville session.
    -> {key: (rows, error_or_None)}

    WHY THIS EXISTS. gap_rows opens its own session per office, and pull_board
    opens another — two logins per office per tick. At one office that was
    invisible; at twenty owners on a 15-minute cadence it is forty logins every
    fifteen minutes, which does not fit in the window at all (a run takes 1-4
    minutes). The tick would not error, either: the pid lock SKIPS an
    overrunning pass, so boards would simply stop arriving for some offices and
    nothing would say so.

    One office failing does NOT abort the rest — its error rides in the tuple,
    the same contract pull_offices_days uses.

    The rqst token is re-captured after every impersonation exit: it belongs to
    the session's current identity, and reusing the pre-impersonation one for
    the next office is how one office ends up reading another's numbers.
    """
    from automations.shared.tableau_patchright import ownerville_session
    out: Dict = {}
    if not offices:
        return out
    with ownerville_session(headless=True, verbose=False,
                            profile_dir=C.PROFILE_DIR,
                            session_wait_s=C.OWNERVILLE_SESSION_WAIT_S,
                            priority="scheduled") as page:
        rqst = cap.capture_rqst(page)
        for cfg in offices:
            impersonated = False
            try:
                # ALWAYS START FROM MASTER. A previous office's exit may not
                # have taken, and ownerville gives an impersonated session the
                # same rqst as master, so the token cannot tell us. Exiting
                # unconditionally costs one call and is the difference between
                # this office's reps and the last one's.
                _exit_imp_always(page)
                office_rqst = rqst = cap.capture_rqst(page) or rqst
                if (cfg.get("ov") or "") != "impersonate":
                    # The master office publishes whatever the session is on.
                    # Check it IS master before believing its rows — the same
                    # assertion knocks_pull makes for the board pull.
                    _assert_master(page, cfg)
                if cfg.get("ov") == "impersonate":
                    from automations.focus_office_att.aliases import load_aliases
                    from automations.focus_office_att.run_all_owners import (
                        _exit_impersonation, _find_owner_and_impersonate,
                        _navigate_to_office_access)
                    _exit_impersonation(page)
                    _navigate_to_office_access(page)
                    aliases_raw = load_aliases()
                    office_rqst, reason = _find_owner_and_impersonate(
                        page, cfg["name"], aliases_raw)
                    if not office_rqst:
                        raise RuntimeError("Couldn't impersonate %r: %s"
                                           % (cfg["name"], reason))
                    impersonated = True
                    # PROVE THE SWITCH, exactly as the board pull does.
                    # _find_owner_and_impersonate only means confirmImpersonate
                    # was called; ownerville hands an impersonated session the
                    # same rqst as master, so nothing in the token says which
                    # office answered. Until this call the gap list was
                    # UNVERIFIED and its only check was _own_reps_only, which
                    # compares it against the board — so a gap list could only
                    # be trusted when a board existed to check it against.
                    # That is why an office whose board comes back empty could
                    # not have its gaps posted at all: nothing could attribute
                    # them, and an unattributable gap list is the "who are
                    # these?" post (Calvin's reps in Raf's chat, 2026-09-01).
                    # Asserting here makes the gap list stand on its own.
                    from automations.rashad_metrics.knocks_pull import (
                        assert_impersonating)
                    assert_impersonating(page, office_rqst, cfg["name"],
                                         aliases_raw, verbose=False)
                try:
                    _pin_campaign(page, office_rqst,
                                  cfg.get("campaign_id", ""))
                    rows = cap.fetch_time_tracking(page, office_rqst,
                                                   day.strftime("%m/%d/%Y"))
                finally:
                    if impersonated:
                        from automations.focus_office_att.run_all_owners import (
                            _exit_impersonation)
                        _exit_impersonation(page)
                        # Back to the master identity — and to a NEW token.
                        rqst = cap.capture_rqst(page)
                over = [r for r in rows
                        if cap._int(r.get("minutesSinceLastKnock"))
                        > C.GAP_THRESHOLD_MIN]
                over.sort(key=lambda r: -cap._int(r.get("minutesSinceLastKnock")))
                out[cfg["key"]] = (over, None)
            except Exception as e:  # noqa: BLE001 — one office, not the pass
                out[cfg["key"]] = ([], e)
    return out


def gap_rows(cfg: Dict, day: dt.date) -> List[Dict]:
    """Reps over the gap threshold right now, longest-dark first.

    KEPT AS ITS OWN SECTION (Raf via Megan, 2026-08-28: the knocks board
    replaces the Today's Activity panel, "the bottom over 15 min gap" stays
    separate). It is not redundant with the board's Gaps columns: those are
    the day's CUMULATIVE gap totals, this is who is dark at this minute. One is
    a scorecard, the other is the alert, and merging them would lose the alert.

    Kept as the ONE-OFFICE entry point (probes, --only re-runs). The tick uses
    gap_rows_many, which does the same work for every due office in a single
    session; this delegates to it so there is one implementation of the
    impersonate / pin / fetch dance, not two that can drift.
    """
    rows, err = gap_rows_many([cfg], day).get(cfg["key"], ([], None))
    if err is not None:
        raise err
    return rows


def _date_text(day: dt.date) -> str:
    """'8/28 (Friday)' — the weekday spelled out (Megan, 2026-08-28).

    Not knocks_intraday's version, which is '8/28' and is shared by the Slack
    boards; this one is ours. Built by hand rather than with %-m/%-d, which is
    glibc/BSD only and throws on Windows — every report here has to import on
    both.
    """
    return "%d/%d (%s)" % (day.month, day.day, day.strftime("%A"))


def pull_boards_many(plan: List, day: dt.date, out_dir: Path,
                     guests_out: Optional[Dict] = None) -> Dict:
    """Every due office's board, from ONE ownerville session. -> {key: (pngs,
    rows, err)}

    `guests_out` (optional): filled with {office key: {guest office: {"png",
    "rows"}}} for the reps who knock under an office but belong to somebody
    else. Their board is drawn HERE because this is where their rows and the
    comparison office's rows are both in hand — one pull, two boards. A sink
    rather than a fourth tuple element: three call sites unpack that tuple,
    and a guest is not a fourth thing about the host's own board.

    `plan` is [(cfg, slot), ...]. pull_offices_days has always been able to
    scrape several offices in one session — gap_alerts just never asked it to,
    handing it a one-office job list per office per tick. At twenty owners that
    is twenty logins a tick on top of twenty more for the gap list, inside a
    window that cannot hold them.

    Results are matched BY INDEX, not by name: Jay Turnage is two offices
    (jay_att and jay_ew) with one OwnerVille name and two campaigns, so a
    name-keyed dict would collide them and hand both reports the same rows.
    """
    from automations.rashad_metrics.knocks_pull import (
        campaign_for_office, pull_offices_days)
    from automations.knocks_intraday.run import compare_office

    out: Dict = {}
    if not plan:
        return out
    jobs, order = [], []
    for cfg, _slot in plan:
        jobs.append((cfg["name"], [day], cfg.get("campaign_id") or None))
        order.append(cfg["key"])
    # Chan's comparison line, pulled ONCE for every office that carries it —
    # never once per office.
    #
    # PIN HIS CAMPAIGN EXPLICITLY. "No third element" does not mean "his own
    # campaign" — the ownerville campaign is a sticky SESSION global, so it
    # means "whatever the office before him in this batch pinned". Chan is
    # fiber, so under Raf's board (campaign 3) he came back fine and under
    # Calvin's (Energy Wells, 40) he came back EMPTY — and an empty compare
    # pull raises nothing, so his line just silently vanished from Calvin's
    # board while staying on Raf's. That is the drift knocks_pull.
    # campaign_for_office already warns about, arriving through the one job
    # that opted out of pinning.
    compare = compare_office() if any(C.compares(c) for c, _ in plan) else ""
    compare_i = None
    if compare and compare.strip().lower() not in {
            c["name"].strip().lower() for c, _ in plan}:
        compare_i = len(jobs)
        jobs.append((compare, [day], campaign_for_office(compare)))

    # SCHEDULED, so an on-demand `/knocks` waits for this rather than the other
    # way round. People are enrolled in this board; nobody is enrolled in a
    # slash command. See tableau_patchright.OWNERVILLE_PRIORITY_FILE.
    pulled = pull_offices_days(jobs, verbose=False,
                               profile_dir=str(C.PROFILE_DIR),
                               session_wait_s=C.OWNERVILLE_SESSION_WAIT_S,
                               priority="scheduled")
    chan_rows: List = []
    if compare_i is not None and compare_i < len(pulled):
        _name, _days, _err = pulled[compare_i]
        if _err is not None:
            _log("  ⚠ %s comparison pull failed (%s: %s) — boards go out "
                 "without the line"
                 % (compare, type(_err).__name__, str(_err)[:300]))
        else:
            chan_rows = (_days or {}).get(day) or []
            if not chan_rows:
                # An empty compare pull is not an error, so nothing above says
                # a word — and the line simply is not drawn. That is exactly
                # how it disappeared from Calvin's board for a whole afternoon
                # while Raf's kept it: silence looked like success.
                _log("  ⚠ %s comparison pull returned NO rows for %s "
                     "(campaign=%s) — boards go out without the line"
                     % (compare, day, campaign_for_office(compare) or "(none)"))

    for i, (cfg, slot) in enumerate(plan):
        if i >= len(pulled):
            out[cfg["key"]] = ([], [], RuntimeError("no result for this job"))
            continue
        _name, by_day, err = pulled[i]
        if err is not None:
            out[cfg["key"]] = ([], [], err)
            continue
        rows = (by_day or {}).get(day) or []
        # Reps who knock under this office but belong to another owner come
        # off it here (Carlos's fourteen on Raf's ownerville, 2026-09-25), so
        # the board this posts and the gap texts it sends both cover this
        # office's own reps — a leader in Raf's room being pinged about a gap
        # on somebody else's rep is a text nobody can act on. Their own board
        # is drawn by the daily and intraday runs (total_knocks.guest_board).
        from automations.total_knocks import guests as _guests
        rows, guested = _guests.split(cfg["name"], rows,
                                      logfn=lambda m: _log(m))
        _keep_for_owner_board(cfg, day, rows)
        extra = [(compare, chan_rows)] if (chan_rows and C.compares(cfg)) else []
        # The guests' boards are drawn BEFORE the host's empty-day exit: a day
        # when only they knocked still owes them their board, and the host
        # having no rows says nothing about whether they have any.
        if guests_out is not None and guested:
            from automations.total_knocks import guest_board as _gb
            for guest, g_rows in guested.items():
                try:
                    g_png, _shape = _gb.build(
                        day, guest, g_rows, extra_totals=extra,
                        out_dir=out_dir / "guests",
                        date_text=_date_text(day), logfn=_log)
                    if g_png is not None:
                        guests_out.setdefault(cfg["key"], {})[guest] = {
                            "png": g_png, "rows": g_rows}
                except Exception as e:  # noqa: BLE001 — a guest ≠ the host
                    _log("  ⚠ %s board off %s failed (%s: %s) — %s's own "
                         "board is unaffected"
                         % (guest, cfg["key"], type(e).__name__,
                            str(e)[:160], cfg["key"]))
        if not rows:
            out[cfg["key"]] = ([], [], None)
            continue
        try:
            out[cfg["key"]] = (_render_board(cfg, rows, extra, day, out_dir,
                                             slot), rows, None)
        except Exception as e:  # noqa: BLE001 — one board, not the pass
            out[cfg["key"]] = ([], rows, e)
    return _drop_duplicate_offices(out, plan)


def _keep_for_owner_board(cfg: Dict, day: dt.date, rows: List) -> None:
    """Share this office's own rows with owner_knocks_hourly, if it is one
    the owners' board needs from us.

    Raf 2026-10-29: the owners' hourly knocks board is built off the Lucy ECO
    relay, and Raf's office never relays -- its knocks are THIS pull. So the
    rows it already has in hand are shared instead of scraped a second time.
    share() never raises: the board this pass posts matters more."""
    from automations.owner_knocks_hourly import config as OK, share
    if cfg["key"] in OK.GAP_ALERTS_SHARED:
        share.share(cfg["key"], cfg["name"], day, rows, log=_log)


def _drop_duplicate_offices(out: Dict, plan: List) -> Dict:
    """Two offices cannot legitimately have the SAME reps. Fail the impostor.

    Impersonation can fall THROUGH to the master office instead of raising:
    ownerville hands the impersonated session the same rqst as master, so a
    confirmImpersonate that does not take leaves the pull reading Raf's office
    while believing it is somewhere else. On 2026-09-01 Jay's board came back
    with Raf's exact 37 reps and his exact gap list, and posted into the Energy
    Wells chat titled "Jay — AT&T". Nothing raised, and unlike a blank board
    nobody reading it could tell.

    Identity cannot be read off the session, so it is read off the DATA: if two
    offices in one pass return an identical set of rep ids, at most one of them
    is real. The master office is verified separately (knocks_pull refuses a
    master pull whose signed-in office is not 11280), so it is the one kept and
    the impersonated collider is dropped. Two impersonated offices colliding
    means neither can be trusted, so both go.
    """
    # plan entries are (cfg, slot) here and (cfg, slot, due) in the tick —
    # only the cfg matters, so read position 0 and ignore the rest.
    by_key = {entry[0]["key"]: entry[0] for entry in plan}

    def _ids(rows):
        got = {str(r.get("ID") or r.get("id") or "").strip() for r in rows}
        got.discard("")
        return frozenset(got)

    groups: Dict = {}
    for key, (pngs, rows, err) in out.items():
        if err is not None or not rows:
            continue
        groups.setdefault(_ids(rows), []).append(key)
    for ids, keys in groups.items():
        if len(keys) < 2:
            continue
        masters = [k for k in keys
                   if (by_key.get(k, {}).get("ov") or "") != "impersonate"]
        losers = [k for k in keys if k not in masters[:1]]
        for k in losers:
            names = ", ".join(sorted(keys))
            out[k] = ([], [], RuntimeError(
                "%s returned the SAME %d rep(s) as %s — impersonation fell "
                "through to another office, so these numbers are not this "
                "office's. Refusing to publish them."
                % (k, len(ids), names)))
        _log("  ⚠ identical rep set across %s — kept %s, dropped %s"
             % (", ".join(sorted(keys)),
                masters[0] if masters else "(none)", ", ".join(losers)))
    return out


def _first_knock_goal(day: dt.date, cfg: Optional[Dict] = None) -> "int | None":
    """Minutes since midnight that first knock must beat to read green.

    None on a day with no window (Sunday), which leaves the renderer on its
    own flat default rather than inventing a target for a day nobody works.
    With `cfg`, the OFFICE'S own window for that date (Raf's Saturday is
    9:15, not the org 10:45 -- Raf 2026-10-24).
    """
    window = (C.office_window_on(cfg, day) if cfg
              else C.window_for(day.weekday()))
    if not window:
        return None
    (h, m), _end = window
    return h * 60 + m


def _render_board(cfg: Dict, rows: List, extra: List, day: dt.date,
                  out_dir: Path, slot: str) -> List[Path]:
    """The drawing half of pull_board — no network, so it runs per office
    after the one shared pull."""
    from automations.total_knocks import render as knocks_render
    from automations.knocks_intraday.run import first_name
    _who = " — ".join(x for x in (cfg.get("campaign_label"),
                                  first_name(cfg.get("label") or cfg["name"]))
                      if x)
    _when = _date_text(day) + (" — %s" % slot if slot else "")
    # Broken up by team (Raf 2026-09-13, "the team breakdown for all his
    # daily interval knock dispo posts"). THESE are the interval posts — this
    # office's board goes out every 15 or 30 minutes of the selling day, where
    # knocks_intraday only fires at 2pm / 5:15 / 9pm. Same lookup, same cache.
    # RAF'S IS THE ONLY ONE THAT CHANGES: teams.SALES_BOARDS holds only his
    # sales board, so Calvin's and Jay's boards are untouched.
    from automations.weekly_knock_dispositions import teams as TEAMS
    pngs, shape = knocks_render.render_knocks_boards(
        day, rows=rows, out_dir=out_dir / cfg["key"],
        title_suffix=_who, date_text=_when, extra_totals=extra,
        teams=TEAMS.for_office(cfg["name"], day),
        rate_columns=(C.RATE_COLUMNS if RATES_OVERRIDE is None
                      else RATES_OVERRIDE),
        knocks_green_at=C.KNOCKS_GREEN_AT,
        # FIRST KNOCK greens against the start of THIS DAY's window, not a
        # flat 1:30 PM (Megan 2026-09-12). Saturday starts at 10:45, so every
        # Saturday first-knock came out green and the column said nothing.
        # The window is already kept here for the capture, so the board and
        # the schedule cannot disagree.
        first_knock_green_at=_first_knock_goal(day, cfg),
        sort_by="knocks")
    _log("  %s: %d rep(s) -> %s (%s)"
         % (cfg["key"], len(rows), ", ".join(p.name for p in pngs), shape))
    return list(pngs)


def pull_board(cfg: Dict, day: dt.date, out_dir: Path,
               slot: str = ""):
    """Pull Raf's office for TODAY and render the knock board. -> (pngs, rows).

    This is the board Raf pointed at in his Loom (2026-08-28): the columns off
    OwnerVille's **Disposition by Rep** export — Total Knocks, Total Talk To's,
    First/Last Knock, Total Gaps, Avg Hrs Knocking, then the disposition
    breakdown — in the same colours as the daily board he already gets in
    Slack. No Rep ID column; he dropped it.

    NOTHING NEW IS SCRAPED OR DRAWN HERE. knocks_intraday already builds this
    exact board for the CURRENT day, so this calls the same pull and the same
    renderer. What is different is only the trigger (every 15 minutes) and the
    destination (Raf's iMessage room — the Knocking Chat A-Players since
    2026-09-28, the Alphalete Partners chat before that).

    The office is pulled through `pull_offices_days`, which checks
    `is_master_office` first: on Lucy 1 the login IS Raf's office, and
    impersonating yourself fails — that check is why this works for him and why
    the WKD probe never could.
    """
    pngs, rows, err = pull_boards_many([(cfg, slot)], day, out_dir).get(
        cfg["key"], ([], [], None))
    if err is not None:
        raise err
    return pngs, rows


def render(cfg: Dict, pngs, out_dir: Path, slot: str):
    """The boards, as they come. -> [paths]

    Nothing to add any more: the campaign, the office, the date and the clock
    are all in the board's own title band now, so the second header this used
    to draw was pure duplication.

    Images, not a PDF: a PDF arrives as a grey document tile you have to tap
    to see (Raf, 2026-08-27). The tall roster that once needed one is gone.
    """
    return [Path(p) for p in pngs]


def _guest_gaps(gaps: List[Dict], rows: List[Dict]) -> List[Dict]:
    """The gap rows belonging to the reps on `rows` — the mirror image of
    _own_reps_only, pointed at a guest's board instead of the host's.

    Carlos asked for the gaps specifically ("just the unassigned section with
    the time gap", 2026-09-25), and after the split his fourteen are the names
    _own_reps_only strips out of Raf's list. Matching on the board's rows, not
    on the roster, so a rep who is on the board under a slightly different
    spelling still carries their own gap line."""
    if not gaps or not rows:
        return []
    mine = {_norm_rep(r.get("Rep") or r.get("rep")) for r in rows}
    mine.discard("")
    return [g for g in gaps if _norm_rep(g.get("name")) in mine]


def _praise_tick(cfg: Dict, office_key: str,
                 now: Optional[dt.datetime] = None) -> bool:
    """Is this the tick for the day's positive call-out? The last tick before
    the office's window ends OR the call-out cutoff hits, whichever is first
    (Raf 2026-09-28: "Keep the praise one" -- the 8:30 wall had swallowed it,
    because this window runs to 10pm)."""
    from automations.icd_alerts import gap_callouts as _GC
    local = C.office_now(cfg, now)
    win = C.office_window_on(cfg, local.date())
    return bool(win) and _GC.praise_tick(local, office_key, win[1], C.TICK_MINUTES)


def _floor_due(cfg: Dict, now: Optional[dt.datetime] = None) -> bool:
    """Is the office's once-a-day under-N-knocks text owed? From `at` (sat_at
    on Saturday), office clock, until it has gone out today -- so a tick lost
    to a busy Ownerville session is caught up by the next one in the window."""
    spec = cfg.get("floor_text") or {}
    local = C.office_now(cfg, now)
    at = spec.get("sat_at" if local.weekday() == C.SATURDAY else "at")
    if not at or not C.office_window_on(cfg, local.date()):
        return False
    h, m = C._hhmm(at, (24, 0))
    if h == 24 or (local.hour, local.minute) < (h, m):
        return False
    sent = (_state().get("_floor_sent") or {}).get(cfg["key"])
    return sent != local.date().isoformat()


def _knocks(row: Dict) -> int:
    try:
        return int(float(str(row.get("Total Knocks") or 0).replace(",", "")))
    except ValueError:
        return 0


def floor_text(rows: List[Dict], teams, minimum: int, day: dt.date) -> str:
    """Every rep on today's board under `minimum` doors, team by team, fewest
    first. A team whose reps all made it says so, so the room can see the
    whole office in one text. `teams` None (no sales board) = one list."""
    from automations.weekly_knock_dispositions import teams as TEAMS
    by_team: Dict[str, List] = {}
    for r in rows:
        name = str(r.get("Rep") or "").strip()
        if not name:
            continue
        team = (teams.team_for(name) if teams else "") or TEAMS.UNASSIGNED
        by_team.setdefault(team, []).append((name, _knocks(r)))
    total = sum(len(v) for v in by_team.values())
    under_all = sum(1 for v in by_team.values() for _n, k in v if k < minimum)
    lines = ["Under %d doors today — %s %d/%d"
             % (minimum, day.strftime("%a"), day.month, day.day), ""]
    order = TEAMS.team_order(by_team) if teams else list(by_team)
    for team in order:
        reps = by_team[team]
        under = sorted([x for x in reps if x[1] < minimum],
                       key=lambda x: (x[1], x[0]))
        label = team if teams else "All reps"
        if not under:
            lines += ["%s — ✅ all %d at %d+" % (label, len(reps), minimum), ""]
            continue
        lines.append("%s — %d of %d under" % (label, len(under), len(reps)))
        lines += ["• %s — %d" % (n, k) for n, k in under]
        lines.append("")
    lines.append("Total: %d of %d reps under %d" % (under_all, total, minimum))
    return "\n".join(lines)


def _send_floor_text(cfg: Dict, rows: List[Dict], day: dt.date, *,
                     send: bool, failures: List[str]) -> None:
    """The under-N text, once a day, after the board. Stamped only when it
    really went out, so a failed send is retried on the next tick."""
    spec = cfg.get("floor_text") or {}
    if day != dt.date.today() or not _floor_due(cfg):
        return
    if not rows:
        _log("  %s: under-%s text held — no board rows yet"
             % (cfg["key"], spec.get("min_knocks")))
        return
    if not C.can_text():
        failures.append("%s under-%s text: %s cannot send iMessage"
                        % (cfg["key"], spec.get("min_knocks"), C.this_machine()))
        return
    from automations.b2b_dispositions import text_post as tp
    from automations.weekly_knock_dispositions import teams as TEAMS
    body = floor_text(rows, TEAMS.for_office(cfg["name"], day),
                      int(spec.get("min_knocks") or 0), day)
    try:
        res = tp.send_to_group(spec["group"], body, [], dry_run=not send,
                               allow_textonly=True)
    except Exception as e:  # noqa: BLE001
        failures.append("%s under-%s text: %s: %s"
                        % (cfg["key"], spec.get("min_knocks"),
                           type(e).__name__, str(e)[:200]))
        return
    _log("  %s: under-%s text %s -> %r\n%s"
         % (cfg["key"], spec.get("min_knocks"),
            "TEXT" if send else "PREVIEW", res.get("resolved_name"), body))
    if send:
        data = _state()
        data.setdefault("_floor_sent", {})[cfg["key"]] = day.isoformat()
        _save_state(data)


def _clock_now() -> str:
    now = C.office_now({})
    hour = now.hour % 12 or 12
    return "%d:%02d %s" % (hour, now.minute, "AM" if now.hour < 12 else "PM")


def _guest_board_header(cfg: Dict, guest: str) -> str:
    """'Fiber Team Knocks — 3:00 PM' for a guest with a team name, else the
    old '<guest> knocks'."""
    team = (cfg.get("guest_teams") or {}).get(guest)
    # "Fiber Knocks Board" on Slack AND in the texts (Carlos 2026-10-03).
    return "%s — %s" % (("%s Knocks Board" % team) if team else
                        ("%s Knocks" % guest), _clock_now())


def _guest_gap_header(cfg: Dict, guest: str) -> str:
    """'Fiber 15 min gaps — 3 PM' (same shape as Box's list), else the old
    '15 min of gaps — <guest>'."""
    team = (cfg.get("guest_teams") or {}).get(guest)
    if not team:
        return "%s — %s" % (C.GAP_TEXT_HEADER, guest)
    return "%s 15 min gaps — %s" % (team, _clock_now().replace(":00", ""))


def _post_guest_slack(dest: Dict, guest: str, png, body: str, day: dt.date,
                      *, send: bool, header: str = "") -> None:
    """A guest's board and its gap list to a Slack channel as TWO posts: the
    board loose in the room headed "<header>", the typed list inside one
    thread a day named by `gaps_thread_title` (Carlos 2026-10-03, "like the
    one you have for box"), or loose too when the destination names none.
    `thread_title` threads both. No tags on either."""
    ch = C.dest_channel(dest)
    if not ch:
        raise ValueError("slack destination has no channel_id")
    caption = "*%s*" % (header or dest.get("title") or "%s Knocks" % guest)
    if not send:
        _log("  %s slack:%s PREVIEW — nothing sent" % (guest, dest.get("name") or ch))
        return
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    both_ts = None
    if dest.get("thread_title"):
        both_ts = smp.ensure_named_thread(dest["thread_title"], day,
                                          channel_id=ch).get("thread_ts")
    if png:
        board_ts = both_ts
        if not board_ts and dest.get("board_thread_title"):
            board_ts = smp.ensure_named_thread(dest["board_thread_title"], day,
                                               channel_id=ch).get("thread_ts")
        client.files_upload_v2(channel=ch, file=str(png),
                               initial_comment=caption, thread_ts=board_ts)
    if body:
        gaps_ts = both_ts
        if not gaps_ts and dest.get("gaps_thread_title"):
            gaps_ts = smp.ensure_named_thread(dest["gaps_thread_title"], day,
                                              channel_id=ch).get("thread_ts")
        client.chat_postMessage(channel=ch, text=body, thread_ts=gaps_ts)
    _log("  %s SLACK -> %s%s" % (guest, dest.get("name") or ch,
                                 " (thread)" if both_ts else ""))


def _send_guest_boards(cfg: Dict, guest_due: Dict, guest_boards: Dict,
                       all_gaps: List[Dict], day: dt.date, *, send: bool,
                       failures: List[str]) -> None:
    """Text each guest office's board to ITS rooms, with ITS gap list.

    SEPARATE FROM THE HOST'S ROUTE LOOP, for the reason every route in that
    loop has its own try: one room failing must never cost another. A guest's
    room is also a different audience — the people in it can act on their own
    reps' gaps and on nobody else's, which is the whole reason the board was
    split in the first place.

    Cadence, the anchor bookkeeping and the new-name marks all go through the
    same helpers the host's rooms use, keyed per guest, so a guest room gets
    one board per anchor exactly like everybody else."""
    if not guest_due:
        return
    from automations.b2b_dispositions import text_post as tp

    for guest, dests in guest_due.items():
        info = (guest_boards.get(cfg["key"]) or {}).get(guest) or {}
        png, g_rows = info.get("png"), info.get("rows") or []
        g_gaps = _guest_gaps(all_gaps, g_rows)
        state_key = "%s:%s" % (cfg["key"], _norm_rep(guest).replace(" ", "-"))
        previous, first_of_day = _previous_gap_names(state_key, day)
        body, names = gap_text(g_gaps, previous, first_of_day,
                               header=_guest_gap_header(cfg, guest))
        # LUCY'S HOURLY CALL-OUT rides this text (Megan 2026-09-26: "carlos'
        # reps that are on Raf's dispo ... should be on this"). Their credit
        # checks land on the host's SaraPlus, which the sales board sweep
        # already reads -- so the cross-check is that sweep's state.
        try:
            from automations.icd_alerts import gap_callouts as _GC
            from automations.alphalete_sales_board import state as _SBS
            _recs = ((_SBS.load().get("_records") or {}).get(day.isoformat()) or {})
            # THE CALL-OUT CUTOFF (5pm Sat, 8:30pm Mon-Fri, per-office
            # override) on the office's clock, keyed by the guest's own ECO
            # office. Gates the call-out only -- the board and gap text below
            # keep their own window.
            _gkey = _GC.GUEST_SLACK_KEY.get(_GC._key(guest), "")
            _open = _GC.callouts_allowed(C.office_now(cfg), _gkey)
            if not _open:
                _log("  %s: call-out for %s skipped — past the %s call-out cutoff"
                     % (cfg["key"], guest, _GC.cutoff_label(C.office_now(cfg), _gkey)))
            _line = (_GC.guest_callout(cfg["key"], guest, g_gaps, _recs,
                                       dt.datetime.now(), remember=send) if _open else "")
            _team = (cfg.get("guest_teams") or {}).get(guest)
            if _line and _team:
                _line = "%s — %s" % (_team, _line)      # campaign first (Carlos 2026-10-03)
            if _open:
                # SLACK, NOT THE TEXT: the guest's own ECO alert channel.
                from automations.icd_alerts import post as _P
                _rooms = [c.id for c in (_P.approved_channels().get(_gkey) or [])]
                _praise = ""
                if _praise_tick(cfg, _gkey):
                    _praise = _GC.pace_callout("guest:%s:%s" % (cfg["key"], _gkey), g_rows, dt.datetime.now(), remember=send)
                    if _praise and _team:
                        _praise = "%s — %s" % (_team, _praise)
                for _msg in (_line, _praise):
                    if not _msg:
                        continue
                    _log("  %s: call-out for %s -> %s: %s"
                         % (cfg["key"], guest, ", ".join(_rooms) or "(no slack room)", _msg.splitlines()[0]))
                    if send:
                        for _ch in _rooms:
                            try:
                                # The praise also asks the ROOM before it
                                # posts (fails closed), on top of its marker.
                                if _msg is _praise:
                                    _GC._say(_ch, _msg, dt.datetime.now(), _log)
                                else:
                                    _P._slack(_ch, _msg)
                            except Exception as _e:  # noqa: BLE001
                                _log("  %s: call-out to %s FAILED: %s" % (cfg["key"], _ch, type(_e).__name__))
        except Exception as e:  # noqa: BLE001 -- the call-out never costs the board
            _log("  %s: call-out for %s skipped: %s" % (cfg["key"], guest, type(e).__name__))
        if not png and not body:
            # Never post blank: their reps have not knocked and nobody is
            # over the threshold. Said out loud so a quiet room is visible.
            _log("  %s: no board and no gaps for %s — nothing sent"
                 % (cfg["key"], guest))
            continue
        _log("  %s -> %s: %d rep(s) over %d min%s"
             % (cfg["key"], guest, len(names), C.GAP_THRESHOLD_MIN,
                "" if png else " (no board — text only)"))
        took, boarded = [], []
        for dest in dests:
            # THE BOARD ON ITS OWN CLOCK (board_every_min); the list every tick.
            d_png = png if _board_due(cfg, dest, dt.datetime.now()) else None
            if not d_png and not body:
                # Nothing for this room on this tick (no board owed, nobody
                # over the line): spend the anchor quietly, send nothing.
                took.append(dest)
                continue
            where = C.dest_label(dest)
            try:
                if dest.get("kind") == "slack":
                    # A GUEST'S SLACK ROOM (Carlos 2026-09-29, FIB-1): the
                    # same board and gap list, inside one thread a day when
                    # the destination names one.
                    _post_guest_slack(dest, guest, d_png, body, day, send=send,
                                      header=_guest_board_header(cfg, guest))
                    took.append(dest)
                    if d_png:
                        boarded.append(dest)
                    continue
                if dest.get("kind") != "imessage":
                    _log("  %s %s: only iMessage and Slack are wired for a "
                         "guest room — skipped" % (guest, where))
                    continue
                if not (dest.get("name") or "").strip():
                    _log("  %s %s has no chat name — skipped" % (guest, where))
                    continue
                if not C.can_text():
                    _log("  %s %s SKIPPED — %s cannot send iMessage from a "
                         "LaunchAgent (Messages consent belongs to the "
                         "poller's identity on this box)"
                         % (guest, where, C.this_machine()))
                    failures.append(
                        "%s %s %s: no iMessage from a LaunchAgent on %s"
                        % (cfg["key"], guest, where, C.this_machine()))
                    continue
                # THE BOARD AND THE GAP LIST ARE SEPARATE MESSAGES (Carlos
                # 2026-09-29: "gaps and knocks board should be separate").
                # Board first (FIB-1), then the typed list (FIB-3).
                res = {}
                if d_png:
                    res = tp.send_to_group(dest["name"],
                                           _guest_board_header(cfg, guest),
                                           [d_png], dry_run=not send)
                if body:
                    res = tp.send_to_group(dest["name"], body, [],
                                           dry_run=not send,
                                           allow_textonly=True)
                _log("  %s %s -> %r (%s participants)%s"
                     % (guest, "TEXT" if send else "PREVIEW",
                        res.get("resolved_name"), res.get("participants"),
                        "" if send else " — nothing sent"))
                took.append(dest)
                if d_png:
                    boarded.append(dest)
            except Exception as e:  # noqa: BLE001 — one room ≠ the rest
                failures.append("%s %s %s: %s: %s"
                                % (cfg["key"], guest, where,
                                   type(e).__name__, str(e)[:200]))
                _log("  %s %s FAILED: %s: %s"
                     % (guest, where, type(e).__name__, str(e)[:200]))
        if send and took:
            _mark_dest_anchors(cfg, took, dt.datetime.now())
            _remember_gap_names(state_key, day, names)
        if send:
            for dest in boarded:
                _mark_board(cfg, dest, dt.datetime.now())


def tick(day: dt.date, *, send: bool, only: str = "",
         headless: bool = True, force: bool = False) -> List[str]:
    """One pass. Returns the list of failures (empty = clean).

    No browser session is opened here any more: pull_board calls
    pull_offices_days, which owns its own ownerville session (and its own
    impersonation exit). Two sessions on one profile is the launch race that
    has cost other reports an office.
    """
    offices = [o for o in C.enabled(only)
               if not only or o["key"] in {k.strip().lower()
                                           for k in only.split(",")}]
    if not offices:
        return ["no office matched --only %r" % only]
    slot = C.slot_label()
    out_dir = OUTPUT_DIR / day.strftime("%Y-%m-%d")

    from automations.b2b_dispositions import text_post as tp
    from automations.gap_alerts import email_send

    if send and not getattr(C, "SEND_ENABLED", True):
        _log("SENDING IS PAUSED (config.SEND_ENABLED=False) — building and "
             "reporting only. Flip it to True to resume.")
        send = False

    failures = []
    seen_names = []

    # PASS ONE — who is owed a board, decided with no network at all. Every
    # guard here is arithmetic; the pulls below are the expensive half, and
    # they now happen ONCE for the whole tick instead of twice per office.
    plan = []
    for cfg in offices:
        # Both guards run BEFORE the pull. A skipped tick should cost nothing,
        # and this pull is the expensive half of the run.
        #
        # CADENCE FIRST: an office on 30 or 60 minutes is not owed anything on
        # most ticks, and pulling OwnerVille for a board nobody will be sent is
        # the one cost this job cannot afford at ~40 wakes a day.
        # --only/--force is a hand-run and answers to the person typing it.
        # The stamp on the card is the OFFICE'S clock (see slot_label_for);
        # `slot` above stays the machine's, for the log.
        slot = C.slot_label_for(cfg)
        host_open = (only or force) or C.in_office_window(cfg)
        if not host_open and not _guest_window_open(cfg):
            # Per-office, on the OFFICE'S clock: an enrolled office can sit in
            # another timezone or keep different field hours, and the job-level
            # gate only asks whether ANYONE is out right now.
            _log("%s: outside its window (%s) — skipping"
                 % (cfg["key"], C.office_window_label(cfg)))
            continue
        # WHICH destinations want this tick. If none do, the office is not
        # pulled at all — driving OwnerVille for a board nobody will be sent is
        # the one cost this job cannot afford at ~40 wakes a day.
        # OUTSIDE THE HOST'S WINDOW nothing of the host's is due: the office
        # is being pulled for a guest room whose own hours are open.
        dests = C.destinations(cfg)
        due = [d for d in dests
               if host_open and ((only or force) or _dest_due(d, cfg=cfg))]
        # Drop anything the intraday job is about to post to that same channel.
        # Checked even on a hand-run: --only is for re-sending a board, never
        # for sending the room two of them.
        _dupes = [d for d in due if _intraday_covers(d, cfg)]
        for d in _dupes:
            _log("%s: %s already gets this board from knocks_intraday right "
                 "now — skipping so the channel only gets one"
                 % (cfg["key"], C.dest_label(d)))
        due = [d for d in due if d not in _dupes]
        # A GUEST ROOM OWED A BOARD KEEPS THIS OFFICE IN THE PLAN. Carlos's
        # rooms run on their own cadence, so most ticks one of the two sides
        # is owed nothing — and without this the office is skipped whole, and
        # his board silently never fires on an hour Raf's rooms are quiet.
        guest_due = {}
        for _g, _dests in C.guest_destinations(cfg).items():
            _d = [d for d in _dests
                  if not _past_stop(d, cfg) and not _before_start(d, cfg)
                  and ((only or force) or _dest_due(d, cfg=cfg))]
            if _d:
                guest_due[_g] = _d
        floor_due = host_open and _floor_due(cfg)
        if not due and not guest_due and not floor_due:
            _log("%s: nothing due at %s (%s) — skipping"
                 % (cfg["key"], slot,
                    ", ".join(
                        "%s at %s" % (C.dest_label(d),
                                      "/".join(C.dest_slots(d)))
                        if C.dest_slots(d)
                        else "%s every %dm" % (C.dest_label(d),
                                               C.dest_cadence(d))
                        for d in dests) or "no destinations"))
            continue
        recent = _sent_too_recently(cfg["key"])
        if recent is not None and send:
            _log("%s: last board went out %.1f min ago — skipping this tick "
                 "(min gap %d min). The room already has this."
                 % (cfg["key"], recent, C.MIN_SEND_GAP_MINUTES))
            if not floor_due:
                continue
            due, guest_due = [], {}      # pulled for the under-N text only
        plan.append((cfg, slot, due, guest_due))

    if not plan:
        _terminated_check_once(day, seen_names)
        return failures

    # Filled by the pull below: {office key: {guest office: {png, rows}}}.
    guest_boards: Dict = {}

    # PASS TWO — the network, once. Two sessions for the whole tick (boards,
    # then the gap lists) instead of two per office.
    _log("pulling %d office(s) in one session: %s"
         % (len(plan), ", ".join(c["key"] for c, _s, _d, _g in plan)))
    # NOT `boards`: the per-office rendered images are assigned to `boards`
    # inside the send loop below, which rebound this dict after the first
    # office and made the second iteration crash with
    # "'list' object has no attribute 'get'" (2026-09-01, live).
    try:
        pulled_boards = pull_boards_many([(c, s) for c, s, _d, _g in plan],
                                         day, out_dir, guests_out=guest_boards)
    except OwnervilleBusy as e:
        # NOT a failure — a skipped tick. One ownerville session per machine
        # (a private Chrome profile is not a private session), and the long
        # scheduled builds hold it for as much as two hours. Running anyway is
        # what this lock exists to stop: two runs on one session impersonate
        # over each other and neither can tell whose reps it read. Another tick
        # is five minutes away, so this says so and stands down rather than
        # queueing behind the build and firing a pile of stale alerts at once.
        _log("SKIPPED this tick — %s" % str(e)[:220])
        _terminated_check_once(day, seen_names)
        return failures
    # A BACKDATED RUN GETS NO GAP LIST. "minutesSinceLastKnock" is measured
    # from RIGHT NOW, so for any past day every rep reads as inactive for a
    # thousand-plus minutes — a wall of red that says nothing except that
    # yesterday ended. The board is history and travels fine; the gap list is a
    # live signal and does not.
    try:
        gaps_by_key = (gap_rows_many([c for c, _s, _d, _g in plan], day)
                       if day == dt.date.today() else {})
    except OwnervilleBusy as e:
        # The boards are already pulled and are worth sending; only the live
        # gap list is missing, and it degrades to absent exactly as it does on
        # a backdated run.
        _log("  ⚠ gap list skipped — %s" % str(e)[:180])
        gaps_by_key = {}

    # THE SESSION IDENTITY CHECK, before anything is sent. See _wrong_account.
    if _wrong_account(plan, pulled_boards):
        who = C.expected_owner() or "this machine's owner"
        msg = ("WRONG OWNERVILLE ACCOUNT on %s — every office we tried to "
               "impersonate came back 'not found'. This box must be logged in "
               "as %s. NOTHING was sent this tick, including the master "
               "office's board: on the wrong account that board is another "
               "office's numbers under our owner's name."
               % (C.this_machine(), who))
        _log(msg)
        failures.append(msg)
        _terminated_check_once(day, seen_names)
        return failures

    # PASS THREE — render and send. No network except the sending itself.
    for cfg, slot, due, guest_due in plan:
        pngs, rows, pull_err = pulled_boards.get(cfg["key"], ([], [], None))
        if pull_err is not None:
            failures.append("%s: %s: %s" % (cfg["key"], type(pull_err).__name__,
                                            str(pull_err)[:200]))
            _log("%s PULL FAILED: %s: %s"
                 % (cfg["key"], type(pull_err).__name__, str(pull_err)[:200]))
            continue

        if not pngs:
            # Visible absence, never a blank board — the standing rule. Before
            # the field is out there are simply no rows, and that is not news.
            #
            # SAY WHAT WAS ASKED FOR. "no rows yet" is the same sentence
            # whether the office genuinely has not knocked, or we impersonated
            # the wrong owner, or we pinned a campaign that office does not
            # run — three very different problems (2026-09-01: Jay came back
            # empty on both campaigns while Raf and Calvin posted, and this
            # line could not tell which). The probe that would answer it is a
            # `rerun`, which the daily cap blocks, so the scheduled tick has to
            # answer for itself.
            _log("%s: no board rows at %s (office=%r ov=%s campaign=%s "
                 "day=%s) — trying the gap list on its own"
                 % (cfg["key"], slot, cfg["name"], cfg.get("ov"),
                    cfg.get("campaign_id") or "(map default)", day))

        # AN EMPTY BOARD NO LONGER COSTS THE GAP LIST (Megan 2026-09-02:
        # "let's make sure at least gaps are getting posted in the chat").
        # This used to `continue`, so an office whose Disposition grid came
        # back empty went completely silent — which is what Calvin and Jay's
        # chats saw all day while the gap feed itself was fine. The two are
        # different pulls off different pages (p=89 board, p=510 time
        # tracker); a campaign that blanks one does not necessarily blank the
        # other, and the gap list is the ALERT half — the part somebody acts
        # on. It travels alone, as text with no flyer attached.
        #
        # Safe only because gap_rows_many now asserts the impersonated office
        # itself. _own_reps_only, the check that catches a gap list belonging
        # to another office, compares it against the BOARD — with no board it
        # passes everything through, so before that assert this would have
        # posted exactly the unattributable list it exists to stop.
        board_empty = not pngs

        seen_names += [str(r.get("Rep") or r.get("rep") or "").strip()
                       for r in rows]
        # A failed gap pull costs the section, never the board — the board is
        # the thing Raf asked for and it is already in hand.
        # A BACKDATED RUN GETS NO GAP LIST. "minutesSinceLastKnock" is measured
        # from RIGHT NOW, so for any past day every rep reads as inactive for a
        # thousand-plus minutes — a wall of red that says nothing except that
        # yesterday ended. The board is history and travels fine; the gap list
        # is a live signal and does not.
        if day != dt.date.today():
            gaps = []
            _log("  gap list SKIPPED — %s is not today, and 'minutes since "
                 "last knock' is only meaningful live" % day)
        else:
            gaps, gap_err = gaps_by_key.get(cfg["key"], ([], None))
            if gap_err is not None:
                # A failed gap pull costs the SECTION, never the board — the
                # board is already in hand.
                gaps = []
                _log("  gap list SKIPPED (%s: %s)"
                     % (type(gap_err).__name__, str(gap_err)[:160]))
            # A SALE RESTARTS THE CLOCK (Megan 2026-12-30), for the host's
            # list, the guests' lists and both call-outs, all cut from this.
            from automations.shared import gap_clock as _CLK
            gaps = _CLK.restart_gaps(gaps, _CLK.sale_minutes(
                SALE_ROOMS.get(cfg["key"], ())), C.GAP_THRESHOLD_MIN)
        # BEFORE the trim: _own_reps_only keeps only names on the HOST's
        # board, which is now exactly what the guests' names are not. Their
        # own list is cut from this copy below.
        all_gaps = list(gaps)
        gaps = _own_reps_only(cfg, gaps, rows)
        # LUCY'S CALL-OUT FOR THE HOST'S OWN REPS (Raf, 2026-09-26), to the
        # office's main Slack room, every 30 minutes, crossed against the
        # sales board sweep's credit checks. Never costs the gap list.
        try:
            from automations.icd_alerts import gap_callouts as _GC
            _room = _GC.HOST_SLACK.get(cfg["key"]) if C.in_office_window(cfg) else None
            # THE CALL-OUT CUTOFF (5pm Sat, 8:30pm Mon-Fri, per-office
            # override) on the office's clock. The gap list below is a report,
            # not a call-out, and keeps its own window.
            if _room and not _GC.callouts_allowed(C.office_now(cfg), cfg["key"]):
                _log("  %s: call-out skipped — past the %s call-out cutoff"
                     % (cfg["key"], _GC.cutoff_label(C.office_now(cfg), cfg["key"])))
                _room = None
            if _room:
                from automations.alphalete_sales_board import state as _SBS
                _recs = ((_SBS.load().get("_records") or {}).get(day.isoformat()) or {})
                _line = _GC.guest_callout(cfg["key"], "own", gaps, _recs,
                                          dt.datetime.now(), remember=send)
                from automations.icd_alerts import post as _P
                # THE POSITIVE ONE ON THE LAST TICK OF THE DAY (Megan
                # 2026-09-26): the day's numbers -- the last tick before the
                # window ends or the call-out cutoff, whichever is first.
                _praise = ""
                if _praise_tick(cfg, cfg["key"]):
                    _praise = _GC.pace_callout(cfg["key"], rows, dt.datetime.now(), remember=send)
                for _msg in (_line, _praise):
                    if not _msg:
                        continue
                    _log("  %s: call-out -> %s: %s" % (cfg["key"], _room, _msg.splitlines()[0]))
                    if send:
                        if _msg is _praise:
                            _GC._say(_room, _msg, dt.datetime.now(), _log)
                        else:
                            _P._slack(_room, _msg)
        except Exception as _e:  # noqa: BLE001
            _log("  %s: call-out skipped: %s" % (cfg["key"], type(_e).__name__))
        previous, first_of_day = _previous_gap_names(cfg["key"], day)
        body, gap_names = gap_text(gaps, previous, first_of_day,
                                   header=gap_header(cfg),
                                   room="%s-gaps" % cfg["key"], remember=send)
        newly = ([] if first_of_day
                 else [n for n in gap_names if n not in previous])
        # NAME THE OFFICE. Without it the tick log read perfectly while the
        # chats were wrong: two "7 rep(s) over 15 min" lines in a pass say
        # nothing about WHOSE reps they were (2026-09-01).
        _log("  %s: %d rep(s) over %d min, %d new%s"
             % (cfg["key"], len(gap_names), C.GAP_THRESHOLD_MIN, len(newly),
                (" (" + ", ".join(newly) + ")") if newly else ""))
        if board_empty:
            # Nothing to say at all — no board AND nobody over the threshold.
            # That is the ordinary quiet case, not a fault: never post blank.
            if not body:
                _log("  %s: no board and no gaps — nothing sent" % cfg["key"])
                # A catch-up slot was ANSWERED: the pull worked and there was
                # nothing to say. Stamp it, or every tick until the window
                # closes would drive OwnerVille again for the same empty day.
                if send:
                    _mark_dest_anchors(cfg, [d for d in due
                                             if C.dest_catch_up(d)],
                                       dt.datetime.now())
                # …for the HOST. A guest whose reps did knock still has a
                # board waiting, and it goes to a different room.
                _send_guest_boards(cfg, guest_due, guest_boards, all_gaps,
                                   day, send=send, failures=failures)
                continue
            _log("  %s: board empty — sending the gap list alone (no flyer)"
                 % cfg["key"])
        boards = [] if board_empty else render(cfg, pngs, out_dir, slot)
        if PREVIEW_DM and boards:
            try:
                _log("  preview DM -> Megan: %s"
                     % preview_dm(boards[0], slot)["file"])
            except Exception as e:  # noqa: BLE001
                _log("  preview DM failed: %s: %s"
                     % (type(e).__name__, str(e)[:160]))
        # ROUTES ARE INDEPENDENT, and each gets its own try. An office can be
        # enrolled for several chats, several channels and email at once (the
        # sign-up form asks exactly that), and one dead route must never cost
        # the others — a Messages failure taking the inbox copy with it is how
        # an owner ends up with nothing while the log says one thing failed.
        delivered = False
        delivered_dests = []
        for dest in due:
            kind = dest.get("kind")
            where = C.dest_label(dest)
            try:
                if kind == "imessage":
                    if not (dest.get("name") or "").strip():
                        _log("  %s has no chat name — skipped" % where)
                        continue
                    if not C.can_text():
                        # NOT a failure of this office's setup, and it must not
                        # be retried into a hang: macOS grants "control
                        # Messages" per executable identity, and on a box whose
                        # Allow went to the poller rather than to this wrapper
                        # the send BLOCKS on a dialog nobody will click — about
                        # five minutes, every tick. Said out loud each time,
                        # because a silently dropped route is how an owner ends
                        # up with nothing while the log looks fine.
                        _log("  %s SKIPPED — %s cannot send iMessage from a "
                             "LaunchAgent (Messages consent belongs to the "
                             "poller's identity on this box, not this "
                             "wrapper). Slack and email are unaffected."
                             % (where, C.this_machine()))
                        failures.append(
                            "%s %s: no iMessage from a LaunchAgent on %s — "
                            "route it through Slack or email, or hand the send "
                            "to the poller the way b2b_dispositions does"
                            % (cfg["key"], where, C.this_machine()))
                        continue
                    # Resolution runs on a dry run too — it is read-only and it
                    # is the half most likely to be wrong (Lucy removed from the
                    # chat, the room renamed). A preview that skipped it would
                    # prove nothing. ONE send: the gap list as the message text,
                    # the board as its attachment. send_to_group posts the text
                    # first, so the names arrive above the flyer.
                    res = tp.send_to_group(dest["name"], body, boards,
                                           dry_run=not send,
                                           allow_textonly=board_empty)
                    _log("  %s -> %r (%s participants)%s"
                         % ("TEXT" if send else "PREVIEW",
                            res.get("resolved_name"), res.get("participants"),
                            "" if send else " — nothing sent"))
                    delivered = True
                    delivered_dests.append(dest)
                elif kind == "email":
                    res = email_send.send(cfg, boards, body, slot, day,
                                          to_addrs=dest.get("emails") or [],
                                          dry_run=not send)
                    if res.get("skipped"):
                        _log("  EMAIL skipped: %s" % res["skipped"])
                    else:
                        _log("  %s -> %s (%s)"
                             % ("EMAIL" if send else "EMAIL (preview)",
                                ", ".join(res.get("to") or []),
                                res.get("subject")))
                        delivered = True
                        delivered_dests.append(dest)
                elif kind == "slack":
                    channel = C.dest_channel(dest)
                    if not channel:
                        _log("  %s has no channel id — skipped" % where)
                        continue
                    if not boards:
                        # The Slack post is the board image — there is no
                        # text-only form of it, unlike the iMessage leg. Said
                        # out loud: a route that drops in silence is how an
                        # office ends up with nothing while the log looks fine.
                        _log("  %s skipped — no board image to post (the gap "
                             "list went to iMessage as text)" % where)
                        continue
                    # One post a day, and every later board is a reply to it
                    # (Megan 2026-09-20). An office without `thread_daily`
                    # keeps posting at channel level, unchanged.
                    thread_ts = (_daily_thread_ts(cfg, channel, day,
                                                  dry_run=not send)
                                 if dest.get("thread_daily") else "")
                    res = post_slack(cfg, boards[0], slot, day,
                                     channel=channel, dry_run=not send,
                                     thread_ts=thread_ts)
                    _log("  %s -> %s (%s)%s"
                         % ("SLACK" if send else "SLACK (preview)",
                            res.get("channel"), res.get("file"),
                            " in today's thread" if thread_ts else ""))
                    delivered = True
                    delivered_dests.append(dest)
                else:
                    _log("  unknown destination kind %r — skipped" % kind)
            except Exception as e:  # noqa: BLE001
                failures.append("%s %s: %s: %s"
                                % (cfg["key"], where, type(e).__name__,
                                   str(e)[:200]))
                _log("  %s FAILED: %s: %s"
                     % (where, type(e).__name__, str(e)[:200]))

        _send_guest_boards(cfg, guest_due, guest_boards, all_gaps, day,
                           send=send, failures=failures)
        _send_floor_text(cfg, rows, day, send=send, failures=failures)

        if send and delivered:
            # Both stamped only after a route actually took it: a failed send
            # must not block the next retry, and must not consume the "new"
            # marks — those people would then never be flagged.
            _mark_sent(cfg["key"])
            # Per-DESTINATION, because cadence is per-destination: Raf's chat
            # is 15 minutes and his Slack channel is 60, and one stamp for the
            # office would let whichever fired last speak for both.
            _mark_dest_anchors(cfg, delivered_dests, dt.datetime.now())
            _remember_gap_names(cfg["key"], day, gap_names)
    _terminated_check_once(day, seen_names)
    return failures


def _terminated_check_once(day: dt.date, names: List[str]) -> None:
    """Flag anyone on the card who is on the 'Terminated ICDs' tab — ONCE a day,
    not on every tick. Advisory only: it never fails a tick, and it never
    changes what the card says.
    [[feedback_terminated_icd_check]]"""
    names = [n for n in dict.fromkeys(names) if n]
    if not names:
        return
    data = _state()
    key = day.isoformat()
    if (data.get("_terminated") or {}).get(key):
        return
    try:
        from automations.shared import terminated_icds as ti
        ti.alert_terminated(names, report_label="Rep Gap Alerts")
        data.setdefault("_terminated", {})[key] = True
        _save_state(data)
    except Exception as e:  # noqa: BLE001 — advisory, never fatal
        _log("terminated check skipped: %s: %s" % (type(e).__name__, str(e)[:120]))


def preview_dm(pdf: Path, slot: str, user: str = "U04G5HJBGFN") -> Dict:
    """DM the built PDF to Megan for review — the room gets nothing.

    Exists because there is no way to read a file off the runner from the
    laptop: ssh is refused and the control queue has no fetch action, so
    "let me see it before it posts" had no answer that did not involve
    posting it. Same files_upload_v2 path the b2b preview uses.
    """
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    uid = smp._resolve_user_id(client, user)
    channel = client.conversations_open(users=uid)["channel"]["id"]
    client.files_upload_v2(
        file_uploads=[{"file": str(pdf), "filename": pdf.name}],
        channel=channel,
        initial_comment="*[gap alerts preview]* %s — not sent to the room" % slot)
    return {"ok": True, "to": user, "file": pdf.name}


def probe_campaigns(headless: bool = True, office: str = "",
                    campaign: str = "") -> int:
    """READ-ONLY: list the campaigns this login can see, and dump the
    Disposition-by-Rep table's LIVE column headers for each.

    Both halves are needed before Energy Wells can be built, and neither can be
    guessed:

    * the campaign's `invD2DClientId` — the id is what pins a TeleMapper page;
    * its disposition COLUMNS. total_knocks scrapes a FIXED list
      (SHEET_COLUMNS) and RAISES if one is missing, so a campaign whose grid is
      shaped differently does not degrade, it fails. Raf says Energy Wells adds
      "VL" and counts it as a talk-to, which means at minimum a column the
      current scraper neither reads nor sums.

    `office` (optional): impersonate this owner first, for a campaign the
    master login cannot see on its own.
    """
    from automations.shared.tableau_patchright import ownerville_session
    from automations.total_knocks import pull as knocks

    with ownerville_session(headless=headless, verbose=False,
                            profile_dir=C.PROFILE_DIR) as page:
        rqst = cap.capture_rqst(page)
        if office:
            from automations.focus_office_att.aliases import load_aliases
            from automations.focus_office_att.run_all_owners import (
                _exit_impersonation, _find_owner_and_impersonate,
                _navigate_to_office_access)
            _exit_impersonation(page)
            _navigate_to_office_access(page)
            rqst, reason = _find_owner_and_impersonate(page, office,
                                                       load_aliases())
            if not rqst:
                # ANSWERED, not failed. A probe that cannot reach an owner has
                # told you the thing you asked it — and exiting non-zero makes
                # the run watcher open an incident against the LIVE 15-minute
                # report, which is posting perfectly (it did, 2026-08-28).
                # A read-only diagnostic must never page the corrections
                # channel about a report it did not touch.
                _log("ANSWER: %r is not reachable from this login — %s. "
                     "Either the name needs an ICD alias or the owner needs "
                     "Office Access provisioned." % (office, reason))
                return 0
            _log("impersonated %r" % office)

        # THE CAMPAIGN IS A STICKY SESSION-GLOBAL AND IMPERSONATION DOES NOT
        # RESET IT. This probe previously loaded p=89 with no campaign param
        # and reported "missing: nothing" — it was reading RES AT&T's grid
        # while impersonated as an Energy Wells owner, because that is what the
        # session happened to be pinned to. The headers it printed (close,
        # credit check, already has at&t, bill payer not home) are AT&T
        # dispositions; Energy Wells has Not Interested, Presentation and VL.
        # Always pass --campaign and read the campaign name off the page.
        try:
            _extra = ("&invD2DClientId=%s" % campaign) if campaign else ""
            cap._goto(page, "https://v2.ownerville.com/index.cfm?p=%d&rqst=%s%s"
                      % (C.PAGE_DISPOSITION, rqst, _extra))
            page.wait_for_timeout(3000)
            idx = knocks._header_index(page)
            # WHICH campaign is this actually? The page prints its name; the
            # probe must say it, or a header dump proves nothing about which
            # campaign produced it.
            try:
                onscreen = page.evaluate(
                    "() => { const t = (document.body.innerText || '');"
                    " const m = t.match(/RES-?[A-Z& ]{3,20}/); "
                    " return m ? m[0].trim() : ''; }")
            except Exception:  # noqa: BLE001
                onscreen = ""
            _log("campaign=%s onscreen=%r headers (%d): %s"
                 % (campaign or "(session default)", onscreen, len(idx),
                    ", ".join(sorted(idx))))
            missing = [c for c in knocks.SHEET_COLUMNS
                       if c not in {knocks.COL_TOTAL_TALK_TO,
                                    *knocks.TIME_TRACKER_COLUMNS}
                       and knocks._norm(c) not in idx]
            _log("scraper would %s — missing: %s"
                 % ("RAISE" if missing else "WORK AS-IS",
                    ", ".join(missing) if missing else "nothing"))
            # The columns this campaign HAS that the fiber scraper ignores.
            # Short list, and the one that matters: Raf says Energy Wells
            # counts "VL" as a talk-to, so if it is here it has to be added to
            # that campaign's talk-to sum — TALK_TO_PARTS is shared with every
            # fiber board and cannot simply be appended to.
            known = {knocks._norm(c) for c in knocks.SHEET_COLUMNS}
            extra = sorted(h for h in idx if h not in known)
            _log("EXTRA headers this campaign has (%d): %s"
                 % (len(extra), ", ".join(extra)))
        except Exception as e:  # noqa: BLE001
            _log("default headers unavailable (%s: %s)"
                 % (type(e).__name__, str(e)[:160]))

        # WHICH CAMPAIGN ID AM I ON? Calvin is Energy-Wells-only, so whatever
        # this session resolves to after impersonating him IS the Energy Wells
        # id — and that id is what JAY's Energy Wells report will have to pin,
        # because he runs two campaigns and has no safe default.
        #
        # Read off the page's own links rather than a dropdown: the campaign
        # picker is not a <select> here (the earlier dump found only territory,
        # table-length and feedbackModules), and every campaign-scoped link the
        # page builds carries the id.
        try:
            found = page.evaluate(
                "() => { const out = {};"
                " for (const a of document.querySelectorAll('a[href]')) {"
                "   const m = a.href.match(/invD2DClientId=(\\d+)/);"
                "   if (m) { out[m[1]] = (out[m[1]] || 0) + 1; } }"
                " return { ids: out, url: location.href }; }")
            _log("current url: %s" % str(found.get("url"))[:160])
            ids = found.get("ids") or {}
            _log("invD2DClientId seen in page links: %s"
                 % (", ".join("%s (x%s)" % (k, v) for k, v in ids.items())
                    or "none"))
        except Exception as e:  # noqa: BLE001
            _log("campaign-id scan failed (%s)" % type(e).__name__)

        # FIND THE CAMPAIGN PICKER BY ITS OWN TEXT, then click THAT.
        #
        # b2b's _open_campaign_dropdown grabs the first [data-toggle=dropdown]
        # on the page. On Raf's layout that is the NOTIFICATIONS BELL — proved
        # by dumping the menu's raw text and getting "You have 2 inventory
        # alerts | 10 devices are expiring this week". Every "the campaign list
        # is only RES AT&T and BASE Energy" reading came from the wrong menu.
        #
        # The picker is the top-right control whose label IS the current
        # campaign ("RES-ENERGYWELL" on Calvin's screen), so locate it by that
        # text, click it, and read what opens.
        try:
            found = page.evaluate(
                r"""() => {
                  const rx = /^\s*[★*]?\s*(RES[-\w &]*|BASE [-\w &]*|B2B[-\w &]*)\s*$/i;
                  const cands = [...document.querySelectorAll('a,button,span,div')]
                    .filter(e => rx.test((e.innerText || '').trim())
                                 && (e.innerText || '').trim().length < 30
                                 && e.offsetParent !== null);
                  if (!cands.length) return {clicked: false, label: ''};
                  // The SMALLEST match is the label itself, not a wrapper.
                  cands.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
                  const el = cands[0];
                  const label = (el.innerText || '').trim();
                  (el.closest('[data-toggle="dropdown"],a,button') || el).click();
                  const dd = el.closest('.dropdown,.btn-group,li,div');
                  if (dd) { dd.classList.add('open','show');
                            const m = dd.querySelector('.dropdown-menu');
                            if (m) { m.classList.add('show'); m.style.display='block'; } }
                  return {clicked: true, label};
                }""")
            _log("PICKER control: %s" % found)
            page.wait_for_timeout(2500)
            items = page.evaluate(
                r"""() => [...document.querySelectorAll('a,li,span,button')]
                     .filter(e => e.offsetParent !== null)
                     .map(e => {
                       const t = (e.innerText || '').replace(/\s+/g,' ').trim();
                       const blob = [e.getAttribute('href'), e.getAttribute('onclick'),
                                     e.getAttribute('data-id')].filter(Boolean).join(' ');
                       const m = blob.match(/invD2DClientId\D{0,3}(\d{1,6})/i);
                       return (t && t.length < 40 && m) ? (m[1] + ' = ' + t) : null;
                     }).filter(Boolean).slice(0, 30)""")
            for it in dict.fromkeys(items):
                _log("CAMPAIGN %s" % it)
            if not items:
                _log("CAMPAIGN: picker opened but no invD2DClientId items visible")
        except Exception as e:  # noqa: BLE001
            _log("picker click failed (%s: %s)" % (type(e).__name__, str(e)[:140]))

        # THE CAMPAIGN PICKER IS NOT A <select> AND NOT A PLAIN LINK. Calvin's
        # screen shows "RES-ENERGYWELL" in a custom dropdown top-right, so the
        # id exists — the earlier a[href] scan simply never saw it (it found 3
        # and 39, which turned out to be RES AT&T and a third campaign with
        # "bill pull"/"inaccessible no soliciting").
        #
        # So scan the WHOLE document for invD2DClientId — every attribute and
        # every inline script — and pair each id with the nearest readable
        # text. That is what turns an id into a NAME, which is the only way to
        # know we pinned Energy Wells and not something that merely returns
        # rows.
        try:
            pairs = page.evaluate(
                "() => { const out = [];"
                " for (const el of document.querySelectorAll('*')) {"
                "   for (const a of el.attributes || []) {"
                "     const m = String(a.value).match(/invD2DClientId=?[\"']?(\\d+)/);"
                "     if (m) { out.push([m[1], (el.innerText || el.textContent || '')"
                "        .replace(/\\s+/g,' ').trim().slice(0,40)]); } } }"
                " for (const sc of document.querySelectorAll('script')) {"
                "   const txt = sc.textContent || '';"
                "   const re = /invD2DClientId[=:\\s\"']+(\\d+)/g; let m;"
                "   while ((m = re.exec(txt))) { out.push([m[1], '(script)']); } }"
                " return out.slice(0, 60); }")
            seen = {}
            for cid, label in pairs:
                if cid not in seen or (label and label != "(script)"
                                       and seen[cid] == "(script)"):
                    seen[cid] = label
            for cid, label in sorted(seen.items(), key=lambda kv: int(kv[0])):
                _log("PICKER id=%-4s %s" % (cid, label or "(no text)"))
            if not seen:
                _log("PICKER: no invD2DClientId anywhere in the DOM")
        except Exception as e:  # noqa: BLE001
            _log("picker scan failed (%s: %s)" % (type(e).__name__, str(e)[:120]))

        # NAME each candidate id. Two ids in Calvin's links (3 and 39) is not
        # an answer: 3 is RES AT&T, so 39 is PROBABLY Energy Wells — and
        # "probably" is exactly what would hand Jay's Energy Wells report the
        # wrong campaign's numbers while looking perfectly normal. Load each id
        # and read the campaign the page says it is on.
        for cid in sorted((found.get("ids") or {})):
            try:
                cap._goto(page, "https://v2.ownerville.com/index.cfm?p=%d"
                                "&rqst=%s&invD2DClientId=%s"
                          % (C.PAGE_TODAYS_ACTIVITY, rqst, cid))
                page.wait_for_timeout(1800)
                head = page.evaluate(
                    "() => (document.body.innerText || '')"
                    "   .split('\\n').map(s => s.trim())"
                    "   .filter(s => s && s.length < 60).slice(0, 12)")
                _log("id=%s top-of-page: %s" % (cid, " | ".join(head)))
            except Exception as e:  # noqa: BLE001
                _log("id=%s label unavailable (%s)" % (cid, type(e).__name__))

        # Every <select> on the page, so the campaign picker (and its ids) can
        # be found without guessing at the B2B dropdown's shape — that reader
        # returned nothing on this login, which is why the first scan was blind.
        try:
            sels = page.evaluate(
                "() => [...document.querySelectorAll('select')].map(s => ({"
                " name: s.name || s.id || '', n: s.options.length,"
                " opts: [...s.options].slice(0, 12).map(o => "
                "   (o.value || '') + '=' + (o.textContent || '')"
                "     .replace(/\\s+/g, ' ').trim().slice(0, 40)) }))")
            for s in sels:
                if s["n"] and s["n"] < 40:
                    _log("select %r (%d): %s"
                         % (s["name"], s["n"], " | ".join(s["opts"])))
        except Exception as e:  # noqa: BLE001
            _log("select dump failed (%s)" % type(e).__name__)

        for cid in range(1, 0):   # id scan disabled — the dumps above answer it
            url = ("https://v2.ownerville.com/index.cfm?p=%d&rqst=%s"
                   "&invD2DClientId=%d" % (C.PAGE_TIME_TRACKER, rqst, cid))
            try:
                cap._goto(page, url)
                label, _cur = cap.current_campaign(page)
            except Exception as e:  # noqa: BLE001
                label = "(err %s)" % type(e).__name__
            if not label or label.startswith("(err"):
                continue
            _log("campaign id=%-3d %s" % (cid, label))
            # The grid's real headers for this campaign.
            try:
                cap._goto(page, "https://v2.ownerville.com/index.cfm?p=%d"
                                "&rqst=%s&invD2DClientId=%d"
                          % (C.PAGE_DISPOSITION, rqst, cid))
                page.wait_for_timeout(2500)
                idx = knocks._header_index(page)
                heads = sorted(idx)
                _log("    headers(%d): %s" % (len(heads), ", ".join(heads)))
                missing = [c for c in knocks.SHEET_COLUMNS
                           if c not in {knocks.COL_TOTAL_TALK_TO,
                                        *knocks.TIME_TRACKER_COLUMNS}
                           and knocks._norm(c) not in idx]
                if missing:
                    _log("    ⚠ the current scraper would RAISE here — missing: %s"
                         % ", ".join(missing))
            except Exception as e:  # noqa: BLE001
                _log("    headers unavailable (%s: %s)"
                     % (type(e).__name__, str(e)[:120]))
        if office:
            from automations.focus_office_att.run_all_owners import (
                _exit_impersonation)
            _exit_impersonation(page)
    return 0


def probe(day: dt.date, cfg: Dict, headless: bool = True) -> int:
    """READ-ONLY: the rows the board is built from, and their columns.

    Points at the SAME pull the post uses, deliberately. A probe that reads a
    different source can agree with itself while the board is wrong.
    """
    from automations.rashad_metrics.knocks_pull import pull_offices_days
    # The campaign goes with the job, exactly as pull_board sends it. Without
    # it this probe silently reads whatever campaign the office defaults to —
    # which is how Jay's Energy Wells probe came back full of AT&T columns and
    # briefly looked like the pin was broken when only the probe was.
    pulled = pull_offices_days(
        [(cfg["name"], [day], cfg.get("campaign_id") or None)],
        verbose=True, profile_dir=str(C.PROFILE_DIR))
    _name, by_day, err = pulled[0]
    if err is not None:
        _log("PULL FAILED: %s: %s" % (type(err).__name__, str(err)[:300]))
        return 1
    rows = by_day.get(day) or []
    _log("office=%s day=%s rows=%d" % (cfg["key"], day, len(rows)))
    if rows:
        _log("columns=%s" % sorted(rows[0].keys()))
    for r in rows[:25]:
        _log("  %s" % {k: v for k, v in list(r.items())[:8]})
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--send", action="store_true",
                    help="text the group (default: render + resolve only)")
    ap.add_argument("--dry-run", action="store_true",
                    help="explicit preview (the default; here for the house flag)")
    ap.add_argument("--only", default="",
                    help="comma-separated office keys (default: all enabled)")
    ap.add_argument("--date", help="YYYY-MM-DD or 'yesterday' (default today)")
    ap.add_argument("--force", action="store_true",
                    help="run outside the selling-day window")
    ap.add_argument("--headed", action="store_true", help="show the browser")
    ap.add_argument("--rates", action="store_true",
                    help="force the Avg Knocks/Hr + Avg Doors/Rep columns on "
                         "for THIS run, without arming them for the schedule")
    ap.add_argument("--preview-dm", action="store_true",
                    help="build, then DM the PDF to Megan for review "
                         "(the group gets nothing)")
    ap.add_argument("--probe-campaigns", action="store_true",
                    help="READ-ONLY: list campaign ids and dump each "
                         "Disposition table's live column headers")
    ap.add_argument("--office", default="",
                    help="impersonate this owner for --probe-campaigns")
    ap.add_argument("--campaign", default="",
                    help="pin this invD2DClientId before dumping headers — "
                         "REQUIRED to trust the dump, since the campaign is a "
                         "sticky session-global that impersonation does not "
                         "reset")
    ap.add_argument("--probe", action="store_true",
                    help="READ-ONLY: dump the raw Time Tracker rows")
    ap.add_argument("--clean-parent", metavar="TS",
                    help="EDIT an already-posted day's parent (its ts) down to "
                         "the bare title — for a parent written before the "
                         "tags moved into the thread. An edit: nobody is "
                         "pinged. Runs as Lucy, so it has to run on a Lucy")
    ap.add_argument("--channel", default="",
                    help="channel for --clean-parent (default: Raf's room)")
    args = ap.parse_args(argv)

    if args.clean_parent:
        # 9/21: that day's parent went out with the tag wall under its title,
        # then Raf asked for the names in the thread. Only the author can
        # edit, hence a flag here rather than a hand edit from the laptop.
        from automations.shared import slack_metrics_post as smp
        channel = args.channel or SLACK_FALLBACK_CHANNEL
        smp._client().chat_update(channel=channel, ts=args.clean_parent,
                                  text=_parent_text())
        _log("  parent %s in %s is now just its title" % (args.clean_parent,
                                                         channel))
        return 0

    # "yesterday" is for a SCHEDULED recap: a schedule entry's args are fixed
    # text, so it cannot spell out a date. Lala's morning email (Raf
    # 2026-10-08: "a dispositions email every night and every morning") is
    # yesterday's full board, sent before the field is out.
    if (args.date or "").strip().lower() == "yesterday":
        day = dt.date.today() - dt.timedelta(days=1)
    else:
        day = (dt.datetime.strptime(args.date, "%Y-%m-%d").date()
               if args.date else dt.date.today())
    send = args.send and not args.dry_run
    global PREVIEW_DM, RATES_OVERRIDE
    PREVIEW_DM = bool(getattr(args, "preview_dm", False))
    if getattr(args, "rates", False):
        RATES_OVERRIDE = True

    if getattr(args, "probe_campaigns", False):
        return probe_campaigns(headless=not args.headed, office=args.office,
                               campaign=args.campaign)

    if args.probe:
        # Ahead of the window gate on purpose: you diagnose when you can, not
        # only between noon and 8.
        cfg = C.office(args.only) if args.only else C.enabled()[0]
        if not cfg:
            _log("no office %r" % args.only)
            return 1
        return probe(day, cfg, headless=not args.headed)

    if not args.force and not C.any_office_in_window() and not any(
            _guest_window_open(o) for o in C.enabled()):
        # ANY office, not the org window: offices bring their own timezone and
        # hours now, so the job runs whenever somebody's field is out and each
        # office re-checks its own window in tick().
        _log("no office is inside its window right now (org default %s) — "
             "nothing to do" % C.window_label())
        return 0

    with Lock() as lock:
        if not lock.held:
            _log("another tick is still running — skipping this one")
            return 0
        try:
            failures = tick(day, send=send, only=args.only, force=args.force,
                            headless=not args.headed)
        except Exception as e:                       # noqa: BLE001
            # A CRASH IS A FAILURE, and it has to reach _record_failure like
            # any other. It did not: the exception escaped main(), so the
            # streak never incremented, so the 3-strike #claudecorrections
            # alert never fired.
            #
            # 2026-09-07 is what that costs. Lucy 1 lost DNS at 14:15; the
            # ownerville login could not reach a live session and raised
            # straight out of pull_boards_many. 67 ticks in a row died here
            # over three hours, the Partners chat went quiet, the streak file
            # still read 1, and the first anyone knew was the team asking
            # whether Lucy was shut down. The alerting code was correct and
            # simply never got called.
            #
            # Deliberately BROAD. The point is that no exception can put this
            # job back to looking healthy; narrowing it to the session errors
            # we have seen would just re-open the hole for the next one.
            failures = ["%s: %s" % (type(e).__name__, str(e)[:300])]
            _log("TICK CRASHED: %s: %s" % (type(e).__name__, str(e)[:300]))
            traceback.print_exc()

    if failures:
        _record_failure("; ".join(failures), dry_run=not send)
        _log("=== done (%d failure(s)) ===" % len(failures))
        return 1

    _clear_failures(dry_run=not send)
    if send:
        _publish_hub_once(day)
    _log("=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
