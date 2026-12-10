"""Who gets which board, and why anyone is left out.

THE ROSTER IS PER SLOT, because two different people asked for two different
things and both are right:

  2:00 PM  first knocks  ─┐  CODY ONLY. He asked for these two (Slack DM
  5:15 PM  money lap     ─┘  2026-08-24) and Megan scoped them to his channel
                             alone (2026-08-25: "we only want to run this for
                             Cody's channel").

  9:00 PM  end of day        EVERY enrolled office, in its own local 9 PM.
                             Raf, 2026-08-25: "Can we have this Daily knocks
                             Post for every office at 9:00PM CEN please? I want
                             people to look at it at night for break downs, a
                             full view."

Raf wrote "CEN", which reads as one org-wide clock; Megan settled it as each
office's own 9 PM (2026-08-25), so a Michigan office gets its board at 9 PM
Michigan time rather than 10 PM. The org-wide "full view" is therefore not one
simultaneous moment — it rolls across the timezones over an hour.

Enrolment resolves against `office_metrics.OFFICES`, the one registry that
already knows an office's channel, its ownerville name and its cross-workspace
token — so a key here needs no second config.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import List

from automations.office_metrics.offices import ONBOARDED_EXTRA, OFFICES, Office

# The two afternoon slots started as Cody's alone (Megan 2026-08-25). Joseph
# Logan added 2026-10-20 (Eve) when his #logan-legacy-sales channel opened.
# The schedule, the pull and the posting are all multi-office, because the
# 9 PM slot exercises that path every night.
# Vincent Dodson added 2026-12-10 (Megan: "let's send his knock boards 3 times
# a day since he doesn't have lucy eco yet") -- #rsc-sales. Take him off when
# his Lucy ECO machine starts posting the board every 30, same as cody.
INTRADAY_KEYS = ("cody", "joseph", "vincent")

# HOURLY offices: instead of the three fixed slots, they get the full-day board
# EVERY HOUR of the working day (schedule.HOURLY_SLOTS, 12 PM–9 PM office-local),
# posted to the channel named here — which may differ from the office's metrics
# channel. Megan 2026-09-16: trang wants "Raf's board but every hour" in her
# C07QS80KJL8 (#freshsuccess-team) channel, separate from her metrics thread.
# An HOURLY office is DROPPED from the shared eod/first/money slots (see
# `enrolled`) so the 9 PM hourly tick is her only end-of-day board — no
# duplicate. TEMPORARY: she moves to LucyECO soon. [[project_trang_fresh_success]]
HOURLY: dict = {"trang": "C07QS80KJL8"}

# HAMMAD AND SALIK STAY TWO BOARDS — do not merge them (Megan 2026-08-25,
# asked directly). They sit in the same office and share #elite-prime-sales, so
# the channel gets two images seconds apart and it looks like a mistake. It
# isn't: each owner's board is judged on its own reps, which is why the header
# carries the first name. Read the summary rows accordingly — TOTAL, Talk To's
# per Rep and Chan's comparison line are all PER OWNER, not per that channel's
# combined roster.
#
# key -> why this office is held back from EVERY slot, including the 9 PM one.
# A real blocker, not a preference. Printed in the run log so a stale entry
# can't quietly outlive the thing that caused it.
# isaiah was here until 2026-08-25, held back as "gaps-only rows still render as
# no-rows (785ad46)". That stopped being true: render_knocks_boards dispatches on
# knocks_shape(), and a gaps-only office routes to render_telemapper_knocks —
# which carries Gaps + Total Gaps itself, so needs_time_gaps() is False and he
# gets ONE merged image like everyone else (Megan 2026-08-25: "Isaiah should post
# just like the others just with more limited data"). Verified against his real
# 2026-08-21 rows (probe_knocks): shape gaps_only, one 20KB board, not "no rows".
# His knock counts / Talk-To / Sale columns stay blank — ownerville has no
# Disposition page for a wireless office — but First/Last Knock, Gaps and Total
# Gaps are all real. [[project_isaiah_legacy_wireless]]
BLOCKED: dict = {
    # drew came BACK into office_metrics.OFFICES on 2026-09-28, which enrolled
    # him in the 9 PM slot automatically. His first night failed: his
    # knocks_office alias resolves to office NUMBER '22583', which ownerville's
    # Office Access search can't find. Beyond that, Megan the same day: he
    # "does not disposition in OwnerVille, so there are no knocks to draw"
    # (office_metrics.SECTION_OVERRIDES drops his Time Gaps for that reason).
    "drew": "no OwnerVille dispositions (Megan 2026-09-28) — nothing to draw",
    # cody enrolled in Lucy ECO on 2026-11-09: his own Mac relays knocks and
    # posts the board to #aeon-sales every 30 minutes, so the scraped
    # 2 PM / 5:15 PM / 9 PM boards here would double the same room
    # (Megan 2026-11-09: "we should take him off the other knocks posting now").
    "cody": "on Lucy ECO since 2026-11-09 — his machine posts the board every 30 min",
}

# RAF IS NOT IN office_metrics.OFFICES, and that is not an oversight to fix
# there. His local office was folded onto the shared office-metrics CARD in July
# 2026 but never into the office TABLE — he still runs the older
# `automations.daily_metrics.run --owner "Rafael Hidalgo"` module. Adding him to
# OFFICES would enrol him in every report built on that table (office_metrics'
# own runner among them) and double-post metrics he already gets. So he lives
# here, local to the knocks roster, and nowhere else.
#
# Megan 2026-08-25, on the count looking short: "Raf gets metrics every morning
# so I feel like we're missing something."
#
# ov 'master': the rhidalgo login IS office 11280, so he cannot be impersonated —
# `pull_offices_days` sees is_master_office() and routes to pull_master_days_on_page
# instead. knocks_office must therefore match weekly_knock_dispositions.offices.RAF
# ["name"] exactly, which is what is_master_office compares against.
#
# Channel: #alphalete-sales. His Total Knocks board has always gone there; it
# went into that channel's Metrics THREAD, and the intraday boards post
# top-level instead (Megan, same day: "just be posted to the channel so everyone
# can see it"). Irving/Frisco TX -> Central.
RAF_OFFICE = Office(
    key="raf",
    report_id="knocks_intraday_raf",   # knocks-only; his metrics card is elsewhere
    label="Rafael Hidalgo",
    owner="Rafael Hidalgo",
    channel_id="C068PH3RFSM",          # #alphalete-sales
    channel_name="#alphalete-sales",
    sheet_id="",                       # this module writes no Sheet
    knocks_office="Rafael Hidalgo",    # == RAF["name"] -> is_master_office True
    timezone="America/Chicago",
)


# --- offices that moved to the dispositions sign-up ---------------------------
# An office that enrolls through the Daily Dispositions link picks its own
# channels AND its own times, so this module must stop posting to it — otherwise
# the room gets two identical boards seconds apart (Megan 2026-09-01: "they
# should just get removed from knocks_intraday since we want them enrolling in
# the dispositions").
#
# DERIVED, not a hand-kept list: read straight from the same
# gap_alerts/onboarded_offices.json that apply writes, so enrolling an office is
# the ONE action that both wires it there and removes it here. A hand-kept
# BLOCKED entry would be a second place to remember.
#
# Matched on CHANNEL ID, not office key: the two registries key offices
# differently (this one by office_metrics key, that one by the owner's first
# name), and the thing that must not receive two boards is the channel.
_ONBOARDED_JSON = (Path(__file__).resolve().parents[1] / "gap_alerts"
                   / "onboarded_offices.json")


def disposition_channels() -> set:
    """Slack channel ids owned by a LIVE dispositions board — from the sign-up
    file AND from gap_alerts' own hardcoded offices. Best-effort: a read that
    fails means this module keeps posting exactly as it did, which is the safe
    direction — a duplicate board is noise, a board that silently stops is a
    report nobody notices died.

    READING BOTH IS THE POINT (Megan 2026-09-04). This used to read the sign-up
    JSON alone, so it could only ever see offices that came through the link —
    and gap_alerts' FIRST office never did: Raf is a hardcoded row in
    gap_alerts/config.py, and the JSON does not even exist yet. The guard
    returned an empty set every night and dropped nobody, which is how
    #alphalete-lvl1-chat got both boards four minutes apart (9/3: 21:04
    "Knocks & Dispositions — 9:00 PM", 21:08 "Total Knocks — End of Day").
    Calvin and Jay are wired there too and would have repeated it the day
    someone flipped them on."""
    out = set()
    try:
        rows = json.loads(_ONBOARDED_JSON.read_text())
    except Exception:                                # noqa: BLE001
        rows = []
    for r in rows:
        if not isinstance(r, dict) or not r.get("enabled", False):
            continue          # wired-but-off offices are not posting yet
        for d in r.get("destinations") or []:
            if d.get("kind") == "slack" and (d.get("channel_id") or "").strip():
                out.add(d["channel_id"].strip())
    # The hardcoded half. Imported lazily: this module runs on Lucy 3 and must
    # not fail to post because a sibling package moved.
    try:
        from automations.gap_alerts import config as _gap
        for cfg in _gap.OFFICES:
            if not cfg.get("enabled", True):
                continue      # same rule as the file: off means not posting
            for d in _gap.destinations(cfg):
                if d.get("kind") == "slack" and (d.get("channel_id") or "").strip():
                    out.add(d["channel_id"].strip())
    except Exception:                                # noqa: BLE001
        pass

    # THE THIRD SOURCE: offices posting their OWN board from their OWN laptop
    # (automations/icd_alerts). Kash and Cyrus enrolled that way on 2026-09-12
    # and are both on this module's 9 PM roster, so without this they would
    # each have got two boards tonight -- the same collision that put two in
    # #alphalete-lvl1-chat four minutes apart on 9/3.
    #
    # APPROVED ones only, which is what approved_knocks() returns. An office
    # that has enrolled but not been signed off is not posting anything yet,
    # and dropping it here would take away the board it does have.
    #
    # Best-effort like the other two, and for the reason in this docstring: a
    # failed read leaves this module posting exactly as it did. A duplicate is
    # noise; a board that silently stops is a report nobody notices died.
    try:
        from automations.icd_alerts import post as _icd
        for dests in (_icd.approved_knocks() or {}).values():
            for d in dests:
                cid = (d.get("channel_id") or "").strip()
                if cid:
                    out.add(cid)
    except Exception:                                # noqa: BLE001
        pass
    return out


def mirror_collisions(offices: List[Office]) -> List[Office]:
    """Offices whose board is not duplicated in THEIR channel, but IS duplicated
    in a channel theirs mirrors into. Reported, never acted on — see below.

    Raf is the live case (2026-09-04). His board here goes to #alphalete-sales
    and gap_alerts' goes to #alphalete-lvl1-chat: two different rooms, until you
    remember everything in #alphalete-sales is copied into lvl1
    (slack_metrics_post.MIRROR_CHANNELS). So lvl1 gets both boards minutes apart
    — 21:04 "Knocks & Dispositions — 9:00 PM", 21:08 "Total Knocks — End of Day"
    — while #alphalete-sales gets exactly one and would go EMPTY if this module
    dropped him.

    Dropping the office is therefore the wrong fix for a mirror collision: it
    deletes the only copy in the primary room to de-duplicate a copy in the
    mirror. Raf is in the 9 PM slot because Megan put him there on 2026-08-25
    ("Raf gets metrics every morning so I feel like we're missing something"),
    and #alphalete-sales is where every other office's nightly board lands. The
    real fix is to suppress the MIRROR copy for this one post, which needs a
    per-call no-mirror path through slack_metrics_post — Megan's call, not a
    silent one."""
    try:
        from automations.shared.slack_metrics_post import mirror_channels
    except Exception:                                # noqa: BLE001
        return []
    taken = disposition_channels()
    if not taken:
        return []
    return [o for o in offices
            if o.channel_id not in taken
            and set(mirror_channels(o.channel_id)) & taken]


def _drop_enrolled(offices: List[Office]) -> List[Office]:
    """Offices that still need a board from THIS module.

    Matched on the office's OWN channel: that is the room that would receive
    two boards, and dropping it removes the duplicate rather than the board. A
    collision that exists only in a MIRROR is deliberately NOT dropped here —
    see mirror_collisions() for why removing the office would be the wrong
    half."""
    taken = disposition_channels()
    if not taken:
        return offices
    return [o for o in offices if o.channel_id not in taken]


def _has_channel(offices: List[Office]) -> List[Office]:
    """Offices with a Slack channel to post to.

    NO CHANNEL = NOT OWED A BOARD, not a failure (2026-09-15). Joseph Logan
    joined OFFICES on 2026-09-13 with no Slack account (his trackers go by
    email), so the 9 PM slot enrolled him with channel_id "". His board could
    never land: files.completeUploadExternal raised on 9/14, the run exited 1
    and opened failure-knocks_intraday over a board nobody can receive.
    test_every_enrolled_office_has_somewhere_to_post pins this. The day he gets
    a channel_id he is enrolled again on his own."""
    return [o for o in offices if (o.channel_id or "").strip()]


def _wants_knocks(offices: List[Office]) -> List[Office]:
    """Drop onboarded offices that left "knocks" off their form.

    OPTED OUT = NOT OWED A BOARD (2026-09-29). Adding an office to
    office_metrics.OFFICES enrols it in the 9 PM slot, so an owner who ticked
    every metric EXCEPT the knock board still got one attempted. Drew (9/28) and
    Jairo (9/29) both failed their first night that way — neither dispositions
    in OwnerVille under a name it can find — and each opened
    failure-knocks_intraday for a board they never asked for. Reading the form's
    own `enrolled_reports` makes the opt-out the one place to look; the day an
    owner adds "knocks" back, they're enrolled again on their own. Hardcoded
    offices have no ONBOARDED_EXTRA row and are left as they are."""
    return [o for o in offices
            if o.key not in ONBOARDED_EXTRA
            or "knocks" in (ONBOARDED_EXTRA[o.key].get("enrolled_reports") or [])]


def enrolled(slot_key: str) -> List[Office]:
    """Offices owed `slot_key`'s board, in registry order.

    An unknown slot key returns [] rather than raising — a typo in a caller
    should cost one quiet slot, not crash a nightly run for every office."""
    if slot_key == "eod":
        # Raf rides the 9 PM slot only, and is appended rather than merged into
        # OFFICES so nothing else in the codebase inherits him. See RAF_OFFICE.
        # HOURLY offices are excluded — their 9 PM hourly tick IS their eod board,
        # so riding this slot too would double-post (Megan 2026-09-16).
        # Raf is NOT run through _drop_enrolled (2026-10-24): his dispositions
        # board now posts every 30 in #alphalete-sales too (gap_alerts RAF,
        # "Can we get my knocking report posted on Alphalete Sales every
        # 30minutes"), which puts that channel in disposition_channels and
        # would silently cost him this Total Knocks board. He asked to ADD a
        # board, not swap one, and it is a different picture.
        return _drop_enrolled(_has_channel(_wants_knocks(
            [OFFICES[k] for k in OFFICES if k not in BLOCKED and k not in HOURLY]
            ))) + [RAF_OFFICE]
    elif slot_key in ("first", "money"):
        keys = [k for k in INTRADAY_KEYS if k not in HOURLY]
    elif slot_key.startswith("h"):
        # An hourly slot (h12…h21): HOURLY offices only.
        keys = [k for k in HOURLY if k in OFFICES and k not in BLOCKED]
    else:
        return []
    return _drop_enrolled(_has_channel(_wants_knocks(
        [OFFICES[k] for k in keys if k in OFFICES and k not in BLOCKED])))


def channel_for(office) -> str:
    """The Slack channel THIS office's board posts to. An HOURLY office overrides
    to its own channel (trang's hourly board goes to #freshsuccess-team, not her
    metrics thread); every other office posts to its office.channel_id."""
    return HOURLY.get(getattr(office, "key", ""), office.channel_id)


def everyone() -> List[Office]:
    """Every office this module posts to in any slot — for the idle-tick log."""
    seen, out = set(), []
    for slot_key in ("first", "money", "eod"):
        for o in enrolled(slot_key):
            if o.key not in seen:
                seen.add(o.key)
                out.append(o)
    # HOURLY offices ride only the hourly slots, so they're not covered above.
    for k in HOURLY:
        if k in OFFICES and k not in seen and k not in BLOCKED:
            seen.add(k)
            out.append(OFFICES[k])
    return out


def unknown_keys() -> List[str]:
    """Enrolled keys that are not real offices — a typo here would otherwise be
    an office that silently never posts."""
    return sorted(k for k in set(INTRADAY_KEYS) | set(HOURLY)
                  if k not in OFFICES)


def blocked_lines() -> List[str]:
    """One 'key — reason' line per blocked office, for the run log."""
    return [f"{k} — {why}" for k, why in BLOCKED.items() if k in OFFICES]
