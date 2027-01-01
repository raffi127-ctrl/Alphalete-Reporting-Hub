"""The night send itself — one tick, whatever that tick owes.

    python -m automations.captainship_night_knocks.run --tick            # dry
    python -m automations.captainship_night_knocks.run --tick --send --sample
    python -m automations.captainship_night_knocks.run --notice-test --sample

WHAT A TICK IS. The agent wakes every 5 minutes and asks `schedule.due()` what
is owed right now; ~170 of the ~175 nightly passes have nothing and exit in a
second. The times are NOT in the plist — they are 9 PM in each office's own
zone, which is a moment no calendar-based launchd entry can express. Same shape
as knocks_intraday, and for the same reason.

WHAT IT SENDS. One mail per OFFICE, to that office's owner and Eve, carrying
only its own DAILY TOTAL KNOCKS board (Raf 2026-09-15: "only gets emailed to
the specific individual of the knocks"; Eve: "el owner de la oficina y eve";
addresses in owners.py). The board is drawn by the same functions as the
captainship report's daily section (`knock_dispo_images`), so the night mail
can never disagree with the morning one. Until 2026-09-15 a wave was ONE mail
to the whole captainship distro, threaded wave by wave, with a summary board.

IT RUNS ON LUCY 5 SINCE 1/1/2027 (Megan, 12/31/2026), off Lucy 3's crowded
8 PM — see schedule.machine_for. What follows is why it began on Lucy 3, and
still holds for the nights before that. It impersonates ICDs in ownerville, which needs a live
session, and the captainship gate + the intraday boards already live there.
That last part is also the one collision worth knowing about: the 9 PM eod
slot of `knocks_intraday` fires on the SAME instant on the SAME machine. The
guard below skips a tick while that job is running and picks the wave up on a
later pass, which is why `schedule.GRACE_MIN` is an hour and not fifteen
minutes — a wave that goes out at 9:20 is late, a wave that never goes out is
a bug.

THE SAMPLE WEEKEND (Eve, 2026-09-11). The first run of this is unattended, over
a weekend, off zones a scraper harvested on the Friday night. Three things make
that safe, and all three are load-bearing:

  · `--sample` pins the recipients to Raf and Eve (mail.SAMPLE_RECIPIENTS) and
    raises rather than mail anybody else. No ICD, no captain, no distro.
  · `--sample` is also the only mode that trusts `zones.enable_harvested()`.
    `--live` refuses to, so a zone nobody confirmed can never decide when a
    real captainship gets its board.
  · If ANYTHING fails — no zones, no session, no rows, SMTP down — the same
    two people get a plain message at 00:45 Central saying why nothing arrived
    (`--notice`, run off the same tick). Eve's explicit ask: never leave them
    wondering whether it was sent and lost.
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import sys
import traceback
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001 — Windows console, best effort
    pass

from automations.captainship_night_knocks import (
    ingest, mail, schedule as S, state as ST, zones as Z,
)

CT = ZoneInfo("America/Chicago")

# The captainship the sample ran for first. Raf asked for his own
# ("can we start this process for my captainship?", #l10-alphalete 2026-09-11).
SAMPLE_CAPTAIN = "rafael"


def default_captains() -> List[str]:
    """Every captainship whose report carries the daily knocks — Raf's and the
    seven fiber ones (Eve 2026-09-14: "para todas las oficinas de fiber a las
    que tenemos acceso"). Derived from config.SECTION_KINDS, the same fact
    knocks_access_watch uses, so a captainship that gains knocks in the morning
    report gains the night mail the same day. Raf first.

    NDS INCLUDED since 2026-09-15 evening (Eve: "si, hacelo" — the NDS
    captainships' offices get the 9 PM local mail like fiber's). It was held
    out for a few hours because the morning change was all she had asked for;
    their offices' zones and owner addresses were added in the same change.

    B2B HELD OUT (2026-09-28). Their morning report gained the daily knocks
    that day; the 9 PM mail was not asked for, and it needs each office's zone
    and owner address first — the same two things NDS needed. Captain.sections
    also leaves out anything still in config.PREVIEW_KINDS."""
    try:
        from automations.captainship_drafts import config
        keys = [c.key for c in config.CAPTAINS
                if c.flavor != "b2b" and c.key not in HELD_OUT
                and "daily_knocks" in {k for _h, k in c.sections}]
    except Exception:  # noqa: BLE001 — never a night with nobody in it
        keys = []
    if SAMPLE_CAPTAIN in keys:
        keys.remove(SAMPLE_CAPTAIN)
    return [SAMPLE_CAPTAIN] + keys

# Captains whose flavor would pull them in but who were never asked for the 9 PM
# mail. Atef (2026-10-19) went from b2b to nds only so his MORNING report reads
# NDS numbers; his offices' zones and owner addresses are not loaded either.
# Dana (2026-12-08): asked for the morning captainship mail only.
HELD_OUT = {"atef", "dana"}

# Offices that get THEIR OWN 9 PM board with no captainship around them — not
# on any captainship block of the Org Sales Board, so no roster brings them in.
# Rafael 2026-10-24 (mail "Aaron Nimako - knocking report"): "Aaron is an owner
# that was on Lumen and transferred over to Fiber. Can we get him a knocking
# report email to him every night? Just a knocking report, please." On purpose
# NOT config.EXTRA_KNOCK_OWNERS: that would also put him in a captain's morning
# report and in knocks_access_watch. Each name still needs a zone (zones.py) and
# an address (owners.py) like any other office.
SOLO_KEY = "solo"
# Rafael 2026-11-04 (mail "Knocking report"): same night mail for Alex Roberts
# (B2B team, so no night roster brings him in; his knocks are on Fiber D2D).
SOLO_OFFICES: Tuple[str, ...] = ("Aaron Nimako", "Alex Roberts")


def _with_solo(rosters: Dict[str, List[str]]) -> Dict[str, List[str]]:
    """The captainship rosters plus the SOLO_OFFICES, always — also off a cache
    written before a name was added. An office already on a captainship roster
    is not listed twice (it would be mailed once anyway: state.office_sent)."""
    out = {k: list(v) for k, v in rosters.items() if k != SOLO_KEY}
    on_board = {Z.normalize(i) for v in out.values() for i in v}
    solo = [i for i in SOLO_OFFICES if Z.normalize(i) not in on_board]
    if solo:
        out[SOLO_KEY] = solo
    return out

OUT_DIR = Path("output") / "night_knocks"
# Our OWN Chrome profile: one browser per profile dir, and this runs in the
# same evening as the intraday boards and the captainship gate.
PROFILE_DIR = (Path(__file__).resolve().parents[1] / "uploaded" / "_shared"
               / ".browser_profile_night_knocks")

# Jobs that hold the machine's ownerville session. A tick that lands while one
# of these is running steps aside and tries again on the next pass.
BUSY_PATTERNS = ("automations.knocks_intraday.run",
                 "automations.captainship_drafts.run",
                 # The address harvest holds the session for ~45 minutes and it
                 # is the thing this whole module is waiting on — a wave that
                 # elbows into it costs the zones every later night needs.
                 "automations.captainship_night_knocks.harvest_zones")

# THE FIRST NIGHT THE SAMPLE MAY GO OUT. The harvest that places Raf's offices
# runs the night of Friday 2026-09-11 at 10 PM Central; before it lands, only
# two of his thirteen ICDs have a zone at all, and a first email showing two
# offices would read as a broken report rather than an unfinished one. So the
# sample starts on the Saturday, with the zones in. Live mode has no such gate.
SAMPLE_FIRST_NIGHT = dt.date(2026, 9, 12)

# THE HARVEST THIS MODULE IS WAITING ON — and why the AGENT owns it rather
# than a person's terminal. The address harvest was first queued by hand from
# Eve's Windows box, which meant the whole weekend depended on that window
# staying open until 10 PM. It does not any more: after 10 PM Central, a tick
# that finds no harvest on disk runs it itself, stands aside for whatever else
# holds the session, and tries again on a later tick. That also makes it a
# RETRY — a harvest that dies at 10 PM Friday is re-attempted Saturday night
# instead of leaving the sample with no zones and nobody awake to notice.
#
# 10 PM: the 9 PM boards (knocks_intraday, same machine) are done by then and
# the 4 AM wave is six hours away.
HARVEST_HOUR = 22

# WHEN THE FAILURE NOTICE GOES OUT: 00:45 Central, about the night that just
# ended. Late enough that the last wave a night can have (9 PM Pacific = 11 PM
# Central, plus the hour of grace) has either gone out or failed; early enough
# that the two people who asked for it read it with the morning.
NOTICE_HOUR, NOTICE_MIN = 0, 45


# ---------------------------------------------------------------------------
# rosters
# ---------------------------------------------------------------------------

def _roster_cache(night: dt.date) -> Path:
    return OUT_DIR / ("roster_%s.json" % night.isoformat())


# Offices that CLOSED but may still sit on a captainship block of the Org Sales
# Board. Without this they would show up every night under "No timezone, so
# left out" — true, but noise. Eve 2026-12-09: "andre burton cerro, apagalo
# for good".
# JC Pascual (Starr, 22976): closed 2026-12-18 (Eve), still a row on the board.
CLOSED_OFFICES = frozenset({"andre burton", "jc pascual"})

# Offices NOT closed but off the nightly mail for now: their owner email and
# zone stay in owners.py / zones.py, so taking them off this list is the whole
# way back. Francisco Castillo (Pat, 22532): failing every night since 12/02
# ("name not found" in ownerville); Raf 2026-12-09: "Frank is on Verizon, I
# think on a retrain". Eve: pause him here only, nothing else.
PAUSED_OFFICES = frozenset({"francisco castillo"})


def _drop_closed(rosters: Dict[str, List[str]]) -> Dict[str, List[str]]:
    # An office the morning knocks leave out until Eve says so is out of this
    # mail too (Karrington Moody, 2026-12-19: ownerville opens Maxamad Aden's
    # 23066 instead of office 21757, so the zone going live on 12/16 only bought
    # a nightly failure). ONE list: taking a name off config.DROP_KNOCK_OWNERS
    # brings the office back in both places.
    from automations.captainship_drafts import config as CC
    dropped = {_owner_key(n) for n in CC.DROP_KNOCK_OWNERS}
    off = CLOSED_OFFICES | PAUSED_OFFICES | dropped
    return {k: [i for i in v if " ".join(i.lower().split()) not in off]
            for k, v in rosters.items()}


def rosters_for(captain_keys: Sequence[str], *, night: Optional[dt.date] = None,
                logfn=print) -> Dict[str, List[str]]:
    """{captain_key: [ICD, …]} off the Org Sales Board — the Sheet is truth.

    Shares `harvest_zones.captain_rosters`, so the people we mail about are
    exactly the people the harvest went looking for.

    CACHED FOR THE NIGHT, and that is not an optimisation, it is a quota rule.
    This is called from a job that wakes every 5 minutes; reading the board on
    every tick would be ~60 Sheets reads across one evening's waves, on top of
    everything else the machine does. §1 of the captainship report has already
    been killed once by that quota (2026-08-23). A captainship roster does not
    change between 8 PM and midnight, so the first tick of a night reads it and
    the rest read the file — and a read that fails falls back to the cache
    rather than cancelling the night.
    """
    from automations.captainship_night_knocks import harvest_zones as HZ
    night = night or dt.datetime.now(dt.timezone.utc).astimezone(CT).date()
    cache = _roster_cache(night)
    try:
        import json
        cached = json.loads(cache.read_text(encoding="utf-8"))
        if all(k in cached for k in captain_keys):
            return _drop_closed(_with_solo(cached))
    except Exception:  # noqa: BLE001 — first tick of the night
        cached = {}

    out: Dict[str, List[str]] = {}
    for key in captain_keys:
        try:
            got = HZ.captain_rosters(key)
        except Exception as exc:  # noqa: BLE001
            logfn("[night-knocks] roster lookup failed for %s (%s: %s)"
                  % (key, type(exc).__name__, exc))
            if key in (cached or {}):
                logfn("[night-knocks] using tonight's cached roster for %s" % key)
                out[key] = list(cached[key])
            continue
        out.update({k: list(v) for k, v in (got or {}).items()})
    if out:
        try:
            import json
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(out, indent=2, sort_keys=True),
                             encoding="utf-8")
        except Exception:  # noqa: BLE001 — a cache that won't write is not a failure
            pass
    return _drop_closed(_with_solo(out))


def any_zone_in_window(now_utc: dt.datetime,
                       grace: Optional[int] = None) -> bool:
    """Could ANY wave be owed right now? Pure clock arithmetic, no Sheet.

    The gate in front of everything else: ~170 of a night's ~288 ticks are
    outside every zone's window, and those must cost nothing at all — no Sheets
    read, no log line, no file. See rosters_for for why that matters.
    """
    g = S.GRACE_MIN if grace is None else grace
    return any(S._zone_is_due(z, now_utc, g) for z in Z.ZONE_LABEL)


def _retry_pending(data: dict) -> set:
    """Office markers tried tonight, never mailed, with tries left."""
    sent = data.get("offices") or {}
    return {k for k, n in (data.get("board_tries") or {}).items()
            if k not in sent and 0 < int(n or 0) < BOARD_TRIES}


def _retry_nights(now_utc: dt.datetime) -> List[dt.date]:
    today_ct = now_utc.astimezone(CT).date()
    return [today_ct, today_ct - dt.timedelta(days=1)]


def retry_owed_on_disk(now_utc: dt.datetime) -> bool:
    """Is a board mid-retry past its wave's normal grace? Local JSON only, no
    Sheet — it sits in the quiet-tick gate (see schedule.RETRY_GRACE_MIN)."""
    if not any_zone_in_window(now_utc, S.RETRY_GRACE_MIN):
        return False
    return any(_retry_pending(ST.load(n)) for n in _retry_nights(now_utc))


def stranded_offices(data: dict, night: dt.date,
                     rosters: Dict[str, List[str]]) -> List[str]:
    """Offices whose board failed a try that night and were never retried to
    the end nor mailed — the 12/08 Eastern hole. Never recorded as a failure,
    so failed_offices() cannot see them; the roster gives their spelling."""
    # One already recorded as a failure is listed there, not twice.
    pend = _retry_pending(data) - {
        ST.office_marker((f.get("reason") or "").split(" — ", 1)[0], night)
        for f in ST.office_failures(data)}
    out: List[str] = []
    for icds in rosters.values():
        for icd in icds:
            if ST.office_marker(icd, night) in pend and icd not in out:
                out.append(icd)
    return out


def captain_display(key: str) -> str:
    """'Raf's Captainship' — what the subject line calls this captainship."""
    if key == SOLO_KEY:
        return "Offices without a captainship"
    try:
        from automations.captainship_drafts import config
        from automations.captainship_drafts import knock_dispo_images as KD
        for cap in config.CAPTAINS:
            if cap.key == key:
                # Same helper the daily summary BOARD titles with, so the
                # subject line and the image inside it can never disagree
                # about what this captainship is called.
                return "%s's Captainship" % KD.captain_short(cap)
    except Exception:  # noqa: BLE001 — a display name is not worth a failure
        pass
    return "%s's Captainship" % key.title()


# ---------------------------------------------------------------------------
# capture
# ---------------------------------------------------------------------------

def _busy() -> Optional[str]:
    """The ownerville-holding job running right now, or None. macOS/Linux only;
    on Windows there is no such job to collide with (nothing schedules there)."""
    import subprocess
    for pat in BUSY_PATTERNS:
        try:
            hit = subprocess.run(["pgrep", "-f", pat], capture_output=True,
                                 timeout=20)
        except Exception:  # noqa: BLE001 — no pgrep (Windows): nothing to guard
            return None
        if hit.returncode == 0 and (hit.stdout or b"").strip():
            return pat
    return None


def _owner_key(name: str) -> str:
    return " ".join((name or "").lower().split())


def office_hours_by_owner(*, logfn=print) -> Dict[str, object]:
    """{normalised owner name: icd_alerts office record} — whatever carries a
    `day_start` / `sat_start` for `first_knock_target`.

    Read ONCE per wave, and best-effort: an office with no record, or a read
    that fails, gets the flat org target it always had, so no board changes
    for an office whose hours nobody has given us.
    """
    try:
        from automations.icd_alerts import offices as O
        return {_owner_key(o.owner): o for o in O.all_offices().values()
                if getattr(o, "owner", "")}
    except Exception as exc:  # noqa: BLE001 — a colour target ≠ the board
        logfn("[night-knocks]   ! office start hours unavailable (%s) — "
              "first knock uses the flat target" % type(exc).__name__)
        return {}


def capture(due: S.Due, *, logfn=print) -> Tuple[List[Tuple[str, Optional[Path]]],
                                                 List[str]]:
    """(boards, notes) for one wave — summary board first, then one per ICD.

    Every board is drawn by `knock_dispo_images`, the captainship report's own
    daily section, so this mail and that report can never disagree about a
    number. An ICD that raises costs its own board and nothing else.

    Returns [(display, canonical, png or None, failure or None), …] — one entry
    per office, no summary: each office's mail carries only its own board (Raf
    2026-09-15), so a board of every office in the wave has nobody to go to.
    png None + failure None = no knocks recorded (still mailed, as a visible
    absence). failure set = the board could not be drawn (not mailed; alerted).
    No Office Access = left out entirely, log only.
    """
    from automations.captainship_drafts import knock_dispo_images as KD
    from automations.focus_office_att.aliases import load_aliases
    from automations.shared.tableau_patchright import ownerville_session
    from automations.total_knocks import render as knocks_render

    root = OUT_DIR / due.local_date.isoformat() / due.captain_key
    offices: List[Tuple[str, str, Optional[Path], Optional[str]]] = []

    aliases_raw = load_aliases()
    pairs = KD.owner_cfgs(list(due.icds), aliases_raw)
    hours = office_hours_by_owner(logfn=logfn)

    with ownerville_session(verbose=True, profile_dir=PROFILE_DIR) as page:
        # CHAN PARK'S LINE, like every other knocks board (Raf, after the first
        # sample 2026-09-12: "Chan's numbers at the top to compare, like the
        # other knocking reports"). Pulled FIRST and in this same session, the
        # way the captainship report's daily section does it — a comparison is
        # a nicety and must never cost its own login. A failed pull costs the
        # teal line and nothing else.
        chan_rows = None
        try:
            chan_rows = KD._chan_daily_rows(page, [], aliases_raw,
                                            due.local_date, logfn=logfn)
        except Exception as exc:  # noqa: BLE001 — a nicety, never the wave
            logfn("[night-knocks]   ! Chan comparison unavailable (%s)"
                  % type(exc).__name__)
        for display, cfg in pairs:
            try:
                rows = KD._daily_rows_for_owner(page, cfg, aliases_raw,
                                                due.local_date)
            except Exception as exc:  # noqa: BLE001 — one ICD ≠ the wave
                logfn("[night-knocks]   x %s: %s: %s"
                      % (display, type(exc).__name__, str(exc)[:160]))
                if KD.is_access_gap(exc):
                    # No Office Access: left out, log only (Eve's standing
                    # rule 2026-09-03 — the mail goes with whoever we can reach).
                    continue
                offices.append((display, cfg.get("name") or display, None,
                                "%s — board unavailable (%s)"
                                % (display, type(exc).__name__)))
                continue
            if not rows:
                # Visible absence, never a blank board (standing rule).
                logfn("[night-knocks]   · %s: no knocks recorded" % display)
                offices.append((display, cfg.get("name") or display, None, None))
                continue
            # apps=None on purpose: the Total Apps column comes off a Tableau
            # crosstab the morning build downloads, and a night send is not
            # worth waking that pipeline. The knock columns are the ask.
            board_rows, apps_by_rep, _apps_n = KD.daily_apps_for_board(rows, None)
            # BROKEN UP BY TEAM, like every other daily knocks board of his
            # (Raf 2026-09-13; wired into knocks_intraday by 18e9e6e1, missed
            # here). Keyed on the alias-canonical owner name, which is what
            # teams.SALES_BOARDS holds — so only Raf's own board changes and
            # every other ICD returns None without a Sheets call. A read that
            # fails costs the team bands and nothing else.
            _teams = None
            try:
                from automations.weekly_knock_dispositions import teams as TEAMS
                _teams = TEAMS.for_office(cfg.get("name") or display,
                                          due.local_date)
            except Exception as exc:  # noqa: BLE001 — bands ≠ the board
                logfn("[night-knocks]   ! %s: team split unavailable (%s)"
                      % (display, type(exc).__name__))
            png = knocks_render.render_total_knocks(
                due.local_date, rows=board_rows,
                out_dir=root / KD._slug(display),
                title_suffix=display, title_prefix="DAILY ",
                extra_totals=KD.compare_totals_for(display, chan_rows),
                apps=apps_by_rep, teams=_teams,
                # FIRST KNOCK greens against THIS office's start on THIS day
                # (Megan 2026-09-12, cddb3ef1) — the same target the office's
                # own channel board uses, so the two never disagree about
                # whether a rep was on time. No hours on file = the flat
                # target, exactly as before.
                first_knock_green_at=knocks_render.first_knock_target(
                    hours.get(_owner_key(cfg.get("name") or display))
                    or hours.get(_owner_key(display)), due.local_date))
            offices.append((display, cfg.get("name") or display, png, None))
            logfn("[night-knocks]   ✓ %s: %d rep(s) → %s"
                  % (display, len(rows), png.name))
    return offices


def harvest_landed() -> bool:
    """Has a harvest ever actually PLACED an office? (Not: did one run.)"""
    try:
        import json
        data = json.loads(Z.HARVESTED_JSON.read_text(encoding="utf-8"))
        return bool(data.get("zones"))
    except Exception:  # noqa: BLE001
        return False


def in_harvest_window(local: dt.datetime) -> bool:
    """May a harvest start at this local (Central) moment?

    TWO WINDOWS, both chosen around what else holds this machine's ownerville
    session:

      22:00-23:00 any day — the 9 PM boards are done, the 4 AM wave is hours
                            away. The original slot.
      09:00-12:00 Sat/Sun — added 2026-09-11 after the first harvest failed at
                            10 PM on a Friday. Without it the only retry landed
                            at 10 PM SATURDAY, hours AFTER the Saturday waves
                            it exists to feed. Weekend mornings are the quietest
                            hours this machine has: the intraday boards' first
                            slot is 2 PM local.
    """
    if HARVEST_HOUR <= local.hour < 23:
        return True
    return local.weekday() in (5, 6) and 9 <= local.hour < 12


def not_this_machine(night: dt.date) -> Optional[str]:
    """The Lucy that owns `night` when it is not this one, else None. A box
    that is not a Lucy (Eve's Windows machine) is never stopped here."""
    from automations.shared import fleet
    from automations.shared.hub_identity import machine_name
    me = machine_name()
    owner = S.machine_for(night)
    return owner if fleet.get(me) is not None and me != owner else None


NEW_OFFICE_HOUR = 12


def place_new_offices(now_utc: dt.datetime, logfn=print) -> bool:
    """Once a day at noon, on the Lucy that sends the nights: read the zone of
    an office whose ownerville access has just landed. await_zone keeps what it
    finds on the box that ran it, and the 4am run has it on Lucy 3 only."""
    local = now_utc.astimezone(CT)
    stamp = OUT_DIR / ("placed_%s.done" % local.date().isoformat())
    if local.hour != NEW_OFFICE_HOUR or stamp.exists():
        return False
    from automations.captainship_night_knocks import await_zone
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text("", encoding="utf-8")      # one try a day, pass or fail
    try:
        await_zone.main([])
    except Exception as exc:  # noqa: BLE001 — tomorrow's pass tries again
        logfn("[night-knocks] new-office check failed: %s: %s"
              % (type(exc).__name__, str(exc)[:200]))
    return True


def maybe_harvest(now_utc: dt.datetime, *, run_it: bool = True,
                  logfn=print) -> bool:
    """Run the address harvest if it has never landed. True if it ran.

    Deliberately ONE attempt per tick and none at all once the file exists:
    ~44 impersonations single-file is a 45-minute job, and the wrapper's own
    guard keeps a second tick from starting while it runs.
    """
    # "THE FILE EXISTS" IS NOT "THE HARVEST WORKED". The first live run
    # (2026-09-11) wrote a complete addresses file in which every single office
    # had failed, and a retry keyed on that file's existence would have stood
    # down for ever on the strength of it. What counts as done is somebody
    # PLACED — so fold in whatever is on disk and ask that instead.
    try:
        ingest.run(logfn=lambda *_a, **_k: None)
    except Exception:  # noqa: BLE001
        pass
    if harvest_landed():
        return False
    local = now_utc.astimezone(CT)
    if not in_harvest_window(local):
        return False
    busy = _busy()
    if busy:
        logfn("[night-knocks] harvest owed but %s is running — later tick" % busy)
        return False
    if not run_it:
        logfn("[night-knocks] harvest owed (no %s yet)" % ingest.IN_JSON)
        return False
    import subprocess
    logfn("[night-knocks] no addresses on disk — running the harvest now "
          "(~45 min, read-only)")
    cmd = [sys.executable, "-u", "-m",
           "automations.captainship_night_knocks.harvest_zones"]
    try:
        proc = subprocess.run(cmd, timeout=75 * 60, capture_output=True,
                              text=True)
    except Exception as exc:  # noqa: BLE001 — a dead harvest is not a dead tick
        logfn("[night-knocks] harvest failed to start: %s: %s"
              % (type(exc).__name__, str(exc)[:200]))
        return False
    tail = "\n".join((proc.stdout or "").splitlines()[-25:])
    logfn("[night-knocks] harvest rc=%d\n%s" % (proc.returncode, tail))
    if proc.returncode == 0:
        ingest.run(logfn=logfn)
    return True


# ---------------------------------------------------------------------------
# one tick
# ---------------------------------------------------------------------------

def footer_lines(icds: Sequence[str], *, sample: bool) -> List[str]:
    """What the reader needs to know about the zones this wave trusted.

    Every ICD placed by the harvest rather than by a person is named here. That
    is the difference between "this is where the office is" and "this is where
    a page said the office is", and on Monday it is the list somebody walks.
    """
    out: List[str] = []
    harvested = [i for i in icds if Z.provenance(i) == "harvested"]
    if harvested:
        out.append("Timezone read automatically (not yet confirmed by a "
                   "person): " + ", ".join(sorted(harvested)) + ".")
    if sample:
        out.append("SAMPLE — this went to Raf and Eve only. The office "
                   "owner did not receive it.")
    return out


def office_recipients(display: str, canonical: str, *,
                      sample: bool) -> List[str]:
    """Who ONE office's mail goes to: its owner + Eve (Eve 2026-09-15), or []
    when the owner has no address on file. Sample stays pinned to Raf + Eve."""
    if sample:
        return list(mail.SAMPLE_RECIPIENTS)
    from automations.captainship_night_knocks import owners
    return owners.recipients(display, canonical)


def tick(now_utc: dt.datetime, *, send: bool, sample: bool,
         captain_keys: Sequence[str], plan: bool = False, logfn=print) -> int:
    """Send whatever is owed at `now_utc`. Returns the number of office mails
    sent.

    ONE MAIL PER OFFICE, to its owner and Eve (Raf + Eve 2026-09-15). The wave
    is still the unit of WORK — one browser session for the offices that close
    at the same instant — but not of mail: nobody receives another office's
    close. Each office is recorded the moment it is sent, so a tick that dies
    halfway re-captures only the offices still owed.

    `plan=True` stops before the browser: it says what is owed and to whom and
    opens nothing. That mode exists for EVE'S WINDOWS BOX, where a dry run is
    not harmless — opening ownerville there steals the session out from under
    the Lucy machines (the one-session rule). A rehearsal that touches the
    browser belongs on Lucy 3, with --tick and no --send.
    """
    if not (plan or any_zone_in_window(now_utc)
            or retry_owed_on_disk(now_utc)):
        return 0          # the quiet 170 ticks: nothing owed, nothing touched

    if plan:
        # THE CREDENTIAL CHECK BELONGS IN THE REHEARSAL, not in the 9 PM wave.
        # This job was built on Eve's Windows box and installed on Lucy 3, and
        # the Gmail app password is a per-machine file — a machine without it
        # builds every board correctly and then fails on the last line, at 9
        # PM, with nobody watching. Never prints the secret: present or not.
        try:
            from automations.scheduled_6_days_out.email_send import app_password
            app_password()
            logfn("[night-knocks] SMTP credential: present on this machine")
        except Exception as exc:  # noqa: BLE001
            logfn("[night-knocks] SMTP credential: MISSING (%s) — this machine "
                  "cannot mail anything" % type(exc).__name__)

    if sample:
        # Fold in whatever the harvest left on disk BEFORE looking at zones.
        # The harvest runs at 10 PM on a Friday and nobody is at a keyboard to
        # paste its output, so the tick that needs those zones is the tick that
        # loads them. Cheap and idempotent: it rewrites one small JSON.
        try:
            ingest.run(logfn=lambda *_a, **_k: None)
        except Exception as exc:  # noqa: BLE001 — no harvest is a state
            logfn("[night-knocks] ingest skipped (%s)" % type(exc).__name__)
        n = Z.enable_harvested()
        logfn("[night-knocks] harvested zones: %d ICD(s) from %s"
              % (n, Z.harvested_source()))

    rosters = rosters_for(captain_keys, logfn=logfn)
    if not rosters:
        logfn("[night-knocks] no roster — nothing can be scheduled")
        return 0

    for key, icds in sorted(rosters.items()):
        missing = Z.unconfirmed(icds)
        logfn("[night-knocks] %s: %d ICD(s), %d placed, %d with no zone"
              % (key, len(icds), len(icds) - len(missing), len(missing)))
        if missing:
            logfn("[night-knocks]   no zone (left out): " + ", ".join(missing))

    # `done` is per night, and a night is a local date — read the state of
    # every date any wave could belong to, not just the runner's today.
    today_ct = now_utc.astimezone(CT).date()
    nights = {today_ct, today_ct - dt.timedelta(days=1)}
    done = set()
    for night in nights:
        done |= ST.markers(ST.load(night))

    owed = S.due(now_utc, rosters, done=done)
    # A wave past its grace still owes the boards that are mid-retry (and
    # only those waves: nothing new is scheduled this late).
    pending = set()
    for night in nights:
        pending |= _retry_pending(ST.load(night))
    if pending:
        have = {d.marker for d in owed}
        for d in S.due(now_utc, rosters, done=done,
                       grace=S.RETRY_GRACE_MIN):
            if d.marker not in have and any(
                    ST.office_marker(i, d.local_date) in pending
                    for i in d.icds):
                owed.append(d)
    if not owed:
        return 0

    busy = None if plan else _busy()
    if busy:
        logfn("[night-knocks] %d wave(s) owed but %s is running — standing by "
              "for the next tick (grace is %d min)"
              % (len(owed), busy, S.GRACE_MIN))
        return 0

    sent = 0
    for d in owed:
        if sample and d.local_date < SAMPLE_FIRST_NIGHT:
            logfn("[night-knocks] %s wave for %s skipped — the sample starts %s"
                  % (d.label, d.local_date, SAMPLE_FIRST_NIGHT))
            continue
        data = ST.load(d.local_date)
        # An office already mailed tonight (an earlier tick that died mid-wave,
        # or the same office listed under two captainships) is not re-sent.
        todo = tuple(i for i in d.icds
                     if not ST.office_sent(data, i, d.local_date))
        logfn("[night-knocks] %s / %s wave / %s — %d office(s), %d still owed"
              % (d.captain_key, d.label, d.local_date, len(d.icds), len(todo)))
        if plan:
            for icd in d.icds:
                to = office_recipients(icd, icd, sample=sample)
                logfn("[night-knocks] PLAN — %r to %s%s"
                      % (mail.office_subject(icd, d.local_date),
                         ", ".join(to) or "NOBODY (no owner email on file)",
                         "" if icd in todo else " (already sent)"))
            continue
        if not todo:
            if send:
                ST.save(d.local_date, ST.record_wave_done(
                    data, d.marker, d.captain_key, 0))
            continue
        sent += _send_wave(d, todo, data, send=send, sample=sample,
                           logfn=logfn)
    return sent


# A board that fails to draw (ownerville stalls — 11/18 Central wave: the
# Office-Access table never loaded for 5 offices in a row, and those owners got
# nothing, Coel Reif among them) is tried again on the next tick, 5 minutes
# later, instead of being written off. Only the LAST try records the failure
# and alerts Eve, so a stall that clears on its own costs nobody an email and
# Eve no alert. Three tries ≈ 10-15 minutes, well inside the 60-min grace.
BOARD_TRIES = 3


def _board_attempt(data: dict, office: str, night: dt.date) -> int:
    """Bump and return this office's board-try count for the night."""
    tries = data.setdefault("board_tries", {})
    key = ST.office_marker(office, night)
    tries[key] = int(tries.get(key) or 0) + 1
    return tries[key]


def _mail_attempt(data: dict, office: str, night: dt.date) -> int:
    """Bump and return this office's failed-SMTP count for the night. Apart
    from board_tries, so a mail outage never uses up the board's own tries;
    the setdefault marks the office as owed a retry past the wave's grace."""
    key = ST.office_marker(office, night)
    data.setdefault("board_tries", {}).setdefault(key, 1)
    tries = data.setdefault("mail_tries", {})
    tries[key] = int(tries.get(key) or 0) + 1
    return tries[key]


def _send_wave(d: "S.Due", todo: Sequence[str], data: dict, *, send: bool,
               sample: bool, logfn=print, retry_boards: bool = True,
               lead: Optional[str] = None) -> int:
    """Capture `todo` (offices of wave `d`) and mail each its own board.
    Returns the number of office mails sent. Shared by the tick and --resend."""
    sent = 0
    try:
        offices = capture(dataclasses.replace(d, icds=tuple(todo)),
                          logfn=logfn)
    except Exception as exc:  # noqa: BLE001 — a dead session ≠ a silent night
        reason = "%s: %s" % (type(exc).__name__, str(exc)[:400])
        logfn("[night-knocks] ✗ capture failed: " + reason)
        logfn(traceback.format_exc()[-1200:])
        data = ST.load(d.local_date)
        # 12/28: the login failed for Jairo's Eastern wave 18 minutes before
        # its grace closed, and nothing marked his offices as owed a retry --
        # so the next tick skipped them while single-board failures got theirs.
        # Mark them mid-retry (setdefault: a dead session is not the board's
        # own fault, so it never uses up its tries).
        if retry_boards and send:
            tries = data.setdefault("board_tries", {})
            for office in todo:
                tries.setdefault(ST.office_marker(office, d.local_date), 1)
            # 12/30: Jess's and Khalil's Eastern waves failed one login, went
            # out on the next tick, and Eve had already been told "NOT sent".
            # Same rule as a failed send: only the BOARD_TRIES-th failure is
            # recorded and alerted. If the retries run out of time before
            # that, the 00:45 notice names the offices (stranded_offices).
            waves = data.setdefault("wave_tries", {})
            waves[d.marker] = n_try = int(waves.get(d.marker) or 0) + 1
            if n_try != BOARD_TRIES:
                logfn("[night-knocks]   ↻ %s / %s wave — capture failed %d "
                      "time(s), again next tick"
                      % (d.captain_key, d.label, n_try))
                ST.save(d.local_date, data)
                return 0
        fresh = ST.is_new_failure(data, captain_key=d.captain_key,
                                  label=d.label, reason=reason)
        data = ST.record_failure(data, captain_key=d.captain_key,
                                 label=d.label, reason=reason)
        ST.save(d.local_date, alert_now(d, data, 1 if fresh else 0,
                                        send=send, logfn=logfn))
        return 0

    # The capture can sit up to 30 min waiting for the ownerville session, and
    # another run may mail this very wave meanwhile. 12/28: a --resend started
    # under the 9 PM tick saved its older copy over the tick's, so five owners
    # who HAD their mail were reported as missing it. Read the night again now.
    data = ST.load(d.local_date)
    n_fail, retry = 0, False
    for display, canonical, png, failure in offices:
        if ST.office_sent(data, display, d.local_date):
            logfn("[night-knocks]   %s: already mailed by another run"
                  % display)
            continue
        if failure is not None and retry_boards and send:
            n_try = _board_attempt(data, display, d.local_date)
            ST.save(d.local_date, data)
            if n_try < BOARD_TRIES:
                logfn("[night-knocks]   ↻ %s — try %d/%d failed, again "
                      "next tick (%s)" % (display, n_try, BOARD_TRIES,
                                          failure))
                retry = True   # wave stays open: the next tick re-captures
                continue
        if failure is None:
            to = office_recipients(display, canonical, sample=sample)
            if not to:
                failure = ("%s — no owner email on file "
                           "(captainship_night_knocks/owners.py)" % display)
        if failure is not None:
            # Nobody gets a broken board; Eve hears about it now.
            logfn("[night-knocks]   ✗ %s" % failure)
            n_fail += ST.is_new_failure(data, captain_key=d.captain_key,
                                        label=d.label, reason=failure,
                                        kind="office")
            data = ST.record_failure(data, captain_key=d.captain_key,
                                     label=d.label, reason=failure,
                                     kind="office")
            continue
        to_addrs = mail.assert_allowed(to, sample=sample)
        subject = mail.office_subject(display, d.local_date)
        msg = mail.build(subject=subject, label=d.label, icds=[display],
                         fire_local=d.fire_local, boards=[(display, png)],
                         footer=footer_lines([display], sample=sample),
                         first=True, to_addrs=to_addrs,
                         lead=lead or "Today's knocking for your office.")
        if not send:
            logfn("[night-knocks] DRY-RUN — would send %r to %s"
                  % (subject, ", ".join(to_addrs)))
            continue
        try:
            mid = mail.send(msg, to_addrs, logfn=logfn)
        except Exception as exc:  # noqa: BLE001 — one office ≠ the wave
            reason = "%s — email not sent (%s: %s)" % (
                display, type(exc).__name__, str(exc)[:300])
            logfn("[night-knocks] ✗ " + reason)
            if retry_boards:
                # The next tick tries this one again. 12/29: Ozzy Centeno's
                # send timed out, the retry mailed him 5 minutes later, and Eve
                # had already been told he got nothing. Only the BOARD_TRIES-th
                # failure is recorded and alerted; later ones just keep trying.
                retry = True
                n_try = _mail_attempt(data, display, d.local_date)
                ST.save(d.local_date, data)
                if n_try != BOARD_TRIES:
                    logfn("[night-knocks]   ↻ %s — send failed %d time(s), "
                          "again next tick" % (display, n_try))
                    continue
            n_fail += ST.is_new_failure(data, captain_key=d.captain_key,
                                        label=d.label, reason=reason,
                                        kind="office")
            data = ST.record_failure(data, captain_key=d.captain_key,
                                     label=d.label, reason=reason,
                                     kind="office")
            continue
        data = ST.record_office_sent(data, display, d.local_date, mid,
                                     d.captain_key, to_addrs)
        ST.save(d.local_date, data)
        sent += 1
    if send and not retry:
        data = ST.record_wave_done(data, d.marker, d.captain_key,
                                   sum(1 for o in offices if o[3] is None))
    if send:
        ST.save(d.local_date, alert_now(d, data, n_fail, send=send,
                                        logfn=logfn))
    return sent


def failed_offices(data: dict, night: dt.date) -> List[str]:
    """Offices whose board or send failed on `night`, still without mail."""
    out: List[str] = []
    for f in ST.office_failures(data):
        reason = f.get("reason") or ""
        if ("board unavailable" not in reason
                and "email not sent" not in reason):
            continue
        name = reason.split(" — ", 1)[0].strip()
        if name and name not in out and not ST.office_sent(data, name, night):
            out.append(name)
    return out


def resend(night: dt.date, offices: Sequence[str], *, send: bool,
           sample: bool, captain_keys: Sequence[str], logfn=print) -> int:
    """Re-draw and mail a PAST night's boards for offices that missed theirs
    (11/18: Coel Reif + 4 more, ownerville stalled). No --office = every office
    whose board failed that night and was never sent. Anyone already mailed for
    that night is skipped, so running it twice sends nobody twice."""
    data = ST.load(night)
    rosters = rosters_for(captain_keys, night=night, logfn=logfn)
    wanted = list(offices) or (failed_offices(data, night)
                               + wave_failed_offices(data, rosters)
                               + stranded_offices(data, night, rosters))
    wanted = [o for o in dict.fromkeys(wanted)
              if not ST.office_sent(data, o, night)]
    if not wanted:
        logfn("[night-knocks] resend %s: nothing owed" % night)
        return 0
    logfn("[night-knocks] resend %s: %s" % (night, ", ".join(wanted)))
    low = {w.lower(): w for w in wanted}
    groups: Dict[Tuple[str, str], List[str]] = {}
    for key, icds in sorted(rosters.items()):
        for icd in icds:
            zone = Z.zone_for(icd)
            if icd.lower() in low and zone:
                low.pop(icd.lower())
                groups.setdefault((key, zone), []).append(icd)
    if low:
        logfn("[night-knocks] resend: not on any roster / no zone: "
              + ", ".join(low.values()))
    sent = 0
    for (key, zone), icds in sorted(groups.items()):
        d = S.Due(captain_key=key, label=Z.ZONE_LABEL.get(zone, zone),
                  zones=(zone,), icds=tuple(icds), local_date=night,
                  fire_local=S._fire_instant(zone, night).astimezone(
                      ZoneInfo(zone)))
        sent += _send_wave(d, icds, ST.load(night), send=send, sample=sample,
                           logfn=logfn, retry_boards=False, lead=LATE_LEAD)
    return sent


# Eve 2026-11-20: a resend says WHY it is late and that today is back to
# normal. The SUBJECT stays exactly the same (owners filter on it); only this
# line at the top changes.
LATE_LEAD = ("Sorry this is late &mdash; a glitch on our side held up last "
             "night's email. Everything is back to normal, and today's will "
             "arrive at the usual time.")


def wave_failed_offices(data: dict, rosters: Dict[str, List[str]]) -> List[str]:
    """Offices of every WHOLE wave that failed (11/19: ownerville died for the
    Pacific wave, so seven captainships' Pacific offices got nothing). A wave
    failure names only captain + zone label, so the offices come from the
    roster: that captain's offices whose zone carries that label."""
    out: List[str] = []
    for f in ST.wave_failures(data):
        for icd in rosters.get(f.get("captain") or "", []):
            zone = Z.zone_for(icd)
            if zone and Z.ZONE_LABEL.get(zone, zone) == f.get("wave")                     and icd not in out:
                out.append(icd)
    return out


def alert_now(d: S.Due, data: dict, n_new: int, *, send: bool,
              logfn=print) -> dict:
    """Mail Eve (mail.ALERT_RECIPIENTS) about THIS wave's problems the moment
    it finishes.

    Eve 2026-09-14, on the 00:45 notice: "por qué a esa hora? no puede ser
    antes?" — a board that failed at 8 PM should not wait until after midnight
    to be heard about. The last `n_new` failures in `data` are this wave's;
    each is stamped `alerted` once the mail goes, which is what keeps the
    00:45 notice from repeating it. A failed alert stamps nothing, so the
    notice still catches it.
    """
    new = list((data.get("failures") or [])[-n_new:]) if n_new > 0 else []
    if not new or not send:
        return data
    import html as _html
    day = "%s %d/%d" % (d.local_date.strftime("%a"), d.local_date.month,
                        d.local_date.day)
    whole = any(f.get("kind") != "office" for f in new)
    what = ("NOT sent" if whole else "%d office board%s missing"
            % (len(new), "" if len(new) == 1 else "s"))
    subject = "%s - Daily Knocks - %s - %s wave - %s" % (
        day, captain_display(d.captain_key), d.label, what)
    body = ("<p><b>%s — %s wave</b></p><p>%s</p><ul>%s</ul>"
            "<p style='color:#777;font-size:12px'>Sent the moment the wave "
            "finished. %s</p>"
            % (_html.escape(captain_display(d.captain_key)), d.label,
               ("Nothing went out for this wave:" if whole else
                "These offices' owners did NOT get their email tonight:"),
               "".join("<li>%s</li>" % _html.escape(f.get("reason") or "")
                       for f in new),
               "State file: output/night_knocks/state_%s.json"
               % d.local_date.isoformat()))
    try:
        mail.send_plain(subject, body, list(mail.ALERT_RECIPIENTS), logfn=logfn)
    except Exception as exc:  # noqa: BLE001 — the 00:45 notice is the backstop
        logfn("[night-knocks] ! immediate alert failed (%s) — the 00:45 "
              "notice will carry it" % type(exc).__name__)
        return data
    stamp = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    for f in new:
        f["alerted"] = stamp
    return data


# ---------------------------------------------------------------------------
# the failure notice
# ---------------------------------------------------------------------------

def notice_due(now_utc: dt.datetime) -> Optional[dt.date]:
    """The night this tick should report on, or None.

    Fires in the window that starts at 00:45 Central and lasts an hour, about
    YESTERDAY — the knocking night that just ended. Sunday nights are not
    reported: nobody knocks, so nothing was owed (schedule.WORKING_WEEKDAYS).
    """
    local = now_utc.astimezone(CT)
    start = local.replace(hour=NOTICE_HOUR, minute=NOTICE_MIN, second=0,
                          microsecond=0)
    if not (start <= local < start + dt.timedelta(hours=1)):
        return None
    night = local.date() - dt.timedelta(days=1)
    if night.weekday() not in S.WORKING_WEEKDAYS:
        return None
    # Nothing was owed before the sample's first night, so there is nothing to
    # explain either — a notice then would be a false alarm.
    return night if night >= SAMPLE_FIRST_NIGHT else None


def notice_html(night: dt.date, data: dict, rosters: Dict[str, List[str]],
                *, sample: bool) -> str:
    """Why nothing (or not everything) arrived. Written for a reader who was
    not watching: what was supposed to happen, what did, and what to do."""
    sent = data.get("sent") or {}
    fails = ST.failures(data)
    bits: List[str] = []
    bits.append("<p><b>Nightly knocking sheet — %s</b></p>"
                % night.strftime("%a %m/%d"))
    if sent:
        bits.append("<p>%d wave(s) did go out: %s.</p>"
                    % (len(sent), ", ".join(sorted(sent))))
    else:
        bits.append("<p>No email went out for this night. Here is why.</p>")

    for key, icds in sorted(rosters.items()):
        missing = Z.unconfirmed(icds)
        bits.append(
            "<p style='margin:6px 0'><b>%s</b>: %d office(s), %d with a known "
            "timezone, %d without.%s</p>"
            % (captain_display(key), len(icds), len(icds) - len(missing),
               len(missing),
               ("<br><span style='color:#777'>No timezone, so left out of "
                "every wave: %s</span>" % ", ".join(missing)) if missing else ""))
    if not rosters:
        bits.append("<p style='color:#b00'>The captainship roster could not be "
                    "read from the Org Sales Board, so no wave could even be "
                    "scheduled.</p>")

    wave_fails = ST.wave_failures(data)
    office_fails = ST.office_failures(data)
    stranded = stranded_offices(data, night, rosters)
    if wave_fails:
        bits.append("<p><b>Emails that did not go out</b></p><ul>")
        for f in wave_fails:
            bits.append("<li>%s — %s wave: %s</li>"
                        % (captain_display(f.get("captain") or ""),
                           f.get("wave"), f.get("reason")))
        bits.append("</ul>")
    if office_fails:
        bits.append("<p><b>Offices whose owner got no email — these need "
                    "fixing</b></p><ul>")
        for f in office_fails:
            bits.append("<li>%s — %s wave: %s</li>"
                        % (captain_display(f.get("captain") or ""),
                           f.get("wave"), f.get("reason")))
        bits.append("</ul>")
    if stranded:
        import html as _html
        bits.append("<p><b>Offices whose board failed and whose owner has had "
                    "no email (retries cut short)</b>: %s</p>"
                    % _html.escape(", ".join(stranded)))
    if not fails and not sent and not stranded:
        bits.append("<p>Nothing raised an error — the schedule simply had "
                    "nothing to send, which means no office in the captainship "
                    "had a confirmed timezone (or the harvest never ran).</p>")

    bits.append("<p style='color:#777;font-size:12px'>Sent automatically "
                "because the email was expected tonight and %s. Next attempt: "
                "the next knocking night (Mon–Sat), same hours. State file: "
                "output/night_knocks/state_%s.json</p>"
                % ("some of it failed" if sent else "nothing arrived",
                   night.isoformat()))
    if sample:
        bits.append("<p style='color:#999;font-size:12px'>This is the sample "
                    "run — it reaches Raf and Eve only.</p>")
    return "".join(bits)


def notice_status(data: dict, expected: int) -> str:
    """The notice's subject tail — what kind of night it was, in three words."""
    sent = data.get("sent") or {}
    if not sent:
        return "not sent"
    if ST.wave_failures(data) or len(ST.sent_captains(data)) < expected:
        return "partly sent"
    n = len(ST.office_failures(data))
    return "sent, %d office board%s missing" % (n, "" if n == 1 else "s")


def notice(now_utc: dt.datetime, *, send: bool, sample: bool,
           captain_keys: Sequence[str], force_night: Optional[dt.date] = None,
           logfn=print) -> int:
    """Send the 'why it didn't arrive' mail, at most once per night."""
    night = force_night or notice_due(now_utc)
    if not night:
        return 0
    data = ST.load(night)
    if ST.notice_sent(data):
        return 0
    if sample:
        Z.enable_harvested()
    rosters = rosters_for(captain_keys, night=night, logfn=logfn)
    sent = data.get("sent") or {}
    fails = ST.failures(data)
    expected = len(captain_keys)
    # Problems already mailed the moment their wave finished (alert_now) are
    # not news at 00:45; only what nobody has been told about yet is.
    unalerted = [f for f in fails if not f.get("alerted")]
    stranded = stranded_offices(data, night, rosters)
    if (sent and not unalerted and not stranded
            and len(ST.sent_captains(data)) >= expected):
        logfn("[night-knocks] %s: everything owed went out%s — no notice"
              % (night, " (problems already alerted)" if fails else ""))
        return 0

    # The notice goes to mail.ALERT_RECIPIENTS, live or sample. It is not the
    # report — it is the answer to "did it go out?" (Eve, 2026-09-11). Raf
    # and Eve until 2026-09-15; Eve only since.
    to_addrs = list(mail.ALERT_RECIPIENTS)
    day = "%s %d/%d" % (night.strftime("%a"), night.month, night.day)
    subject = "%s - Daily Knocks - %s" % (day, notice_status(data, expected))
    html = notice_html(night, data, rosters, sample=sample)
    if not send:
        logfn("[night-knocks] DRY-RUN notice: %r -> %s"
              % (subject, ", ".join(to_addrs)))
        return 0
    mid = mail.send_plain(subject, html, to_addrs, logfn=logfn)
    ST.save(night, ST.record_notice(data, mid))
    return 1


# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tick", action="store_true",
                    help="send whatever is owed right now")
    ap.add_argument("--send", action="store_true",
                    help="actually mail it (without this: dry-run)")
    ap.add_argument("--sample", action="store_true",
                    help="recipients pinned to Raf + Eve; trusts harvested zones")
    ap.add_argument("--live", action="store_true",
                    help="real distro (refuses harvested zones)")
    ap.add_argument("--captain", action="append",
                    help="captain key; repeatable (default: every captainship "
                         "with daily knocks — Raf + fiber)")
    ap.add_argument("--plan", action="store_true",
                    help="say what is owed and open nothing (safe on Windows)")
    ap.add_argument("--notice", action="store_true",
                    help="also run the failure notice for the night just ended")
    ap.add_argument("--notice-test", metavar="YYYY-MM-DD", nargs="?",
                    const="today", help="build the notice for that night now")
    ap.add_argument("--resend", metavar="YYYY-MM-DD",
                    help="re-draw + mail that night's boards that failed")
    ap.add_argument("--office", action="append", default=[],
                    help="with --resend: only this office (repeatable)")
    args = ap.parse_args(argv)

    if args.live and args.sample:
        print("[night-knocks] --live and --sample are mutually exclusive")
        return 2
    sample = not args.live
    keys = args.captain or default_captains()

    now_utc = dt.datetime.now(dt.timezone.utc)
    rc = 0
    if args.send and (args.tick or args.resend):
        night = (dt.date.fromisoformat(args.resend) if args.resend
                 else S.night_of(now_utc))
        owner = not_this_machine(night)
        if owner:
            if args.resend:
                print("[night-knocks] the %s boards were sent from %s and its "
                      "record of who got theirs is there — run this on %s"
                      % (night, owner, owner))
                return 2
            return 0          # the other Lucy's night: a silent tick
    if args.tick and args.send and args.live:
        place_new_offices(now_utc)
    if args.resend:
        n = resend(dt.date.fromisoformat(args.resend), args.office,
                   send=args.send, sample=sample, captain_keys=keys)
        print("[night-knocks] resend: sent=%d" % n)
        return 0
    if args.tick or args.plan:
        # Before anything else: if the addresses this whole module waits on are
        # still not on disk and it is late enough, go get them. See HARVEST_HOUR.
        # SAMPLE ONLY: live refuses harvested zones, so on a Lucy that never
        # had the file (Lucy 5) it would be 45 minutes of ownerville for nothing.
        if sample:
            maybe_harvest(now_utc, run_it=not args.plan)
    if args.tick or args.plan:
        n = tick(now_utc, send=args.send and not args.plan, sample=sample,
                 captain_keys=keys, plan=args.plan)
        if n:
            print("[night-knocks] tick: sent=%d" % n)
    if args.notice_test:
        night = (now_utc.astimezone(CT).date() if args.notice_test == "today"
                 else dt.date.fromisoformat(args.notice_test))
        notice(now_utc, send=args.send, sample=sample, captain_keys=keys,
               force_night=night)
    elif (args.tick and not args.plan) or args.notice:
        notice(now_utc, send=args.send, sample=sample, captain_keys=keys)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
