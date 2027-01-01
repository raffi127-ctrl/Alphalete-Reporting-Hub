"""Post the captured tracker PNGs into their OWN dated thread -- in BOTH
#alphalete-sales AND #top-leaders-alphalete-org.

Each channel gets its OWN copy of the thread (Slack can't share one thread across
channels): a bold dated parent + one ":emoji: Tracker Name" line per tracker,
then each PNG as a threaded reply captioned "*Tracker Name - Mon D*" with the
tracker's emoji reacted onto the parent (the header's checkmark-emoji row).

Layout mirrors the Metrics thread (Megan 2026-07-04). The automation creates its
OWN parent in each channel each morning (find-or-create), posted AS Lucy -- no
human, no dependency on any manual post, not the Metrics thread.

Reuses the shared Slack token path (slack_metrics_post._client -> the 'Lucy'
xoxp user token that daily_metrics uses) and files_upload_v2.

NOTE: #top-leaders-alphalete-org (C067TTGFEFR) is PRIVATE -- Lucy must be a
member or files_upload_v2 there fails with not_in_channel.
"""
from __future__ import annotations

import datetime as dt
import http.client
import os
import socket
import ssl
import time
import urllib.error
from pathlib import Path

from automations.shared import slack_metrics_post as smp

# The same 8 COUNTRY-wide trackers go to three orgs (Raf, 2026-07-14). Same
# images everywhere -- these are country/org-wide boards, not per-office cuts,
# which is why the title dropped "Alphalete". One card per org on the Hub, same
# convention as rashad_metrics (#elevate-sales) / aya_metrics (#indelible-sales).
# Lucy (U0BCFGCR5PV) is a MEMBER of all four channels -- verified 2026-07-14. The
# three private ones (#top-leaders, #elevate-sales, #indelible-sales) fail
# files_upload_v2 with not_in_channel if she is ever removed.
ORG_CHANNELS = {
    "alphalete":   ["C068PH3RFSM",        # #alphalete-sales
                    "C067TTGFEFR",        # #top-leaders-alphalete-org (private)
                    "C09JG28CD27"],       # #alphalete-lvl1-chat (private, Raf 8/23)
    "elevate":     ["C0B3KTCCMT7"],       # #elevate-sales (private)
    "indelible":   ["C0AA85Y3FPE"],       # #indelible-sales (private)
    "palace":      ["C09AVM17PAR"],       # #palace-sales (private)
    "elite_prime": ["C06A6A8ED34"],       # #elite-prime-sales (private)
    "carlos_gp":   ["C07J46MQNUX"],       # #alphalete-gp-sales (private, Carlos)
    "ambient_1":   ["C0B1DHEFVLH"],       # #ambient-sales-1 (private, Cy Wade)
    "aeon":        ["C0849EPM4LD"],       # #aeon-sales (private, Cody Cannon)
    "domin8":      ["C0B395PUUCW"],       # #domin8-nds-sales (was -b2b-; private) — Lucy
                                          # (U0BCFGCR5PV) must be a MEMBER or
                                          # files_upload_v2 → not_in_channel.
    "a_players":   [],                    # #a-players-b2b STOPPED (Carlos
                                          # 2026-10-28) — was C0AJQA8P716 —
                                          # mirrors #alphalete-gp-sales exactly
                                          # (same boards, same B2B-first order).
}
ORGS = list(ORG_CHANNELS)
DEFAULT_ORG = "alphalete"

# Human labels for the Hub card / logs.
ORG_LABEL = {"alphalete": "#alphalete-sales + #top-leaders-alphalete-org + #alphalete-lvl1-chat",
             "elevate": "#elevate-sales",
             "indelible": "#indelible-sales",
             "palace": "#palace-sales",
             "elite_prime": "#elite-prime-sales",
             "carlos_gp": "#alphalete-gp-sales",
             "ambient_1": "#ambient-sales-1",
             "aeon": "#aeon-sales",
             "domin8": "#domin8-nds-sales",
             "a_players": "#a-players-b2b"}

# Per-org tracker ORDER override (Carlos wants the B2B trackers + Box first in his
# channel, 2026-07-14). An org NOT listed here posts in the default pages.py
# order. A tracker id missing from a listed order still posts — appended after the
# listed ones, in default order — so adding a new tracker never silently drops it
# from a custom-ordered feed. Keys are org keys from ORG_CHANNELS; values are
# lists of tracker ids (pages.py `id`s).
# Carlos's B2B-first order: B2B (AT&T, CRU, Box, D2D) first, then AT&T/NDS/Fiber.
# SHARED by both of Carlos's channels so they stay genuinely mirrored — Carlos
# asked for #a-players-b2b to match #alphalete-gp-sales (2026-07-23), and a
# copy-pasted second list would silently drift the day one of them is retuned.
# To let them diverge, give one its own list here instead of this constant.
_B2B_FIRST = [
    "b2b_att_country", "b2b_att_country_cru", "b2b_box",
    "b2b_d2d_consolidated", "att_country", "att_country_internet_only",
    "nds", "quantum_fiber",
]

ORG_ORDER: dict[str, list[str]] = {
    "carlos_gp": _B2B_FIRST,
    "a_players": _B2B_FIRST,     # mirror of #alphalete-gp-sales (Carlos 7/23)
}

# Per-org tracker SELECTION — a channel that wants only a SUBSET of the trackers.
# An org listed here posts EXACTLY these ids, in this order, and NOTHING else; the
# list doubles as its order (no ORG_ORDER entry needed). An org NOT listed posts
# the default org-wide set (pages.default_ids() — everything not opt_in_only),
# still subject to its ORG_ORDER override if any. This is also the ONLY way an
# opt_in_only tracker (e.g. order_tiered_bonus) reaches a channel — so a
# channel-specific board can't leak org-wide.
#
# Cesar/Domin8 2026-07-23: #domin8-b2b-sales wants just B2B AT&T ("National
# Tracker"), B2B AT&T CRU ("National CRU"), and the Order Tiered Bonus ranking.
# Cesar 2026-08-19 (thread on the day's tracker post): add B2B D2D Consolidated.
# Cesar 2026-10-26, in the renamed #domin8-nds-sales ("Lineup!"): the office
# sells NDS now -- "NDS TRACKER" and "ORDER TIERED BONUS" (his third item,
# "Total Production for the Week", has no tracker board yet). Megan 10/27:
# set Atef's trackers up for his ECO enrollment.
ORG_TRACKERS: dict[str, list[str]] = {
    "domin8": ["nds", "order_tiered_bonus"],
}


# --- Offices onboarded via the Tracker Onboarding tool (tracker_onboarding) ---
# A committed sibling JSON that tracker_onboarding.apply regenerates from the
# 'Tracker Onboarding' tab. Each row adds a channel + its ordered tracker subset,
# so the office joins ORG_CHANNELS/ORG_LABEL/ORG_TRACKERS and the daily run + Hub
# card pick it up. STRICT NO-OP when the file is absent (today's state).
import json as _json                              # noqa: E402
from pathlib import Path as _Path                 # noqa: E402

_ONBOARDED_TRACKERS = _Path(__file__).with_name("onboarded_trackers.json")


# --- Orgs that get the trackers BY EMAIL -------------------------------------
# An office whose owner has no Slack account (Joseph Logan / Logan Legacy Group,
# Megan 2026-09-13). Its onboarded row carries `emails` instead of `channel_ids`,
# and post_all mails the day's boards as ONE message from
# alphaletereporting@gmail.com rather than posting them into a thread.
#
# ONE message, not one per board: the Slack thread is what makes eleven images
# read as a single morning post, and an inbox has no equivalent — eleven mails
# would be eleven interruptions.
ORG_EMAILS: dict[str, list[str]] = {}


def _merge_onboarded_trackers() -> None:
    if not _ONBOARDED_TRACKERS.exists():
        return
    try:
        rows = _json.loads(_ONBOARDED_TRACKERS.read_text())
    except Exception:
        return
    for r in rows:
        key = (r.get("key") or "").strip()
        cids = [c for c in (r.get("channel_ids") or []) if c]
        mails = [a.strip() for a in (r.get("emails") or []) if (a or "").strip()]
        if not key or key in ORG_CHANNELS or key in ORG_EMAILS:
            continue                 # never clobber a hardcoded org
        if not cids and not mails:
            continue                 # a row with nowhere to deliver isn't an org
        if mails and cids:
            # Both would mean the same boards land twice, in two places, with no
            # single answer to "did today go out?". Refuse the row rather than
            # pick one for whoever filled it in.
            continue
        if mails:
            ORG_EMAILS[key] = mails
        else:
            ORG_CHANNELS[key] = cids
        ORG_LABEL[key] = r.get("label") or key
        trk = [t for t in (r.get("trackers") or []) if t]
        if trk:
            ORG_TRACKERS[key] = trk   # their exact subset + order


_merge_onboarded_trackers()

# --- Extra channels bolted onto an onboarded org -----------------------------
# org key -> extra channel id(s) that get the SAME thread as the org's own
# channel. Lives HERE and not in onboarded_trackers.json for the same reason
# PAUSED_ORGS does: tracker_onboarding.apply rebuilds every row of that file from
# the Sheet, so a channel hand-added there is wiped by the next --write.
#
# trang (Megan 2026-09-14): Trang wants the country trackers in
# #freshsuccess-team (C07QS80KJL8) alongside #freshsuccess-all-leaders. Same
# FRESH SUCCESS workspace, so the same FS bot token reaches both, and post_all
# already skips a channel that has today's images — so a re-run fills only the
# channel that is missing them. [[project_trang_fresh_success]]
EXTRA_ORG_CHANNELS: dict[str, list[str]] = {
    "trang": ["C07QS80KJL8"],
}
EXTRA_CHANNEL_LABELS: dict[str, str] = {
    "C07QS80KJL8": "#freshsuccess-team",
}
for _xorg, _xcids in EXTRA_ORG_CHANNELS.items():
    if _xorg not in ORG_CHANNELS:
        continue                      # email org, or not onboarded — nothing to extend
    for _xcid in _xcids:
        if _xcid and _xcid not in ORG_CHANNELS[_xorg]:
            ORG_CHANNELS[_xorg].append(_xcid)
            _xlabel = EXTRA_CHANNEL_LABELS.get(_xcid, _xcid)
            if _xlabel not in ORG_LABEL.get(_xorg, ""):
                ORG_LABEL[_xorg] = f"{ORG_LABEL.get(_xorg, _xorg)} + {_xlabel}"

# --- Archived channels -------------------------------------------------------
# A channel archived on Slack's side takes no posts (`is_archived`), so leaving
# it wired opens a 🚨 incident every morning for a channel nobody reads. Stripped
# here, AFTER the extras, because tracker_onboarding.apply rebuilds the Sheet's
# rows into onboarded_trackers.json and would put it straight back.
#
# trang (Megan 2026-11-11): #freshsuccess-all-leaders archived in FRESH
# SUCCESS — "if the channel was archived we no longer need to post in it".
# #freshsuccess-team (EXTRA_ORG_CHANNELS above) keeps getting the trackers.
ARCHIVED_CHANNELS: dict[str, str] = {
    "C07TRPJ7HFH": "#freshsuccess-all-leaders",
}
for _aorg, _acids in list(ORG_CHANNELS.items()):
    _gone = [c for c in _acids if c in ARCHIVED_CHANNELS]
    if not _gone:
        continue
    ORG_CHANNELS[_aorg] = [c for c in _acids if c not in ARCHIVED_CHANNELS]
    _parts = [p for p in ORG_LABEL.get(_aorg, "").split(" + ")
              if p and p not in {ARCHIVED_CHANNELS[c] for c in _gone}]
    ORG_LABEL[_aorg] = " + ".join(_parts) or " + ".join(
        EXTRA_CHANNEL_LABELS.get(c, c) for c in ORG_CHANNELS[_aorg])

# --- Paused orgs -------------------------------------------------------------
# A channel we deliberately do NOT post to right now. This is NOT a failure and
# must not read like one: while an org is here the run never loops it, so it
# can't be counted as a dropped section and can't open a 🚨 incident every
# morning for a decision we made on purpose.
#
# It lives HERE and not in onboarded_trackers.json on purpose:
# tracker_onboarding.apply rebuilds every row of that file from the Sheet
# (_row() in apply.py), so a flag hand-added there is wiped by the next --write.
# The org's wiring is left intact below — un-pausing is deleting one line.
#
# drew / #precisionmanagement-nds-sales (C0A7871FAUV): conversations.history has
# returned channel_not_found since 2026-08-15 06:53 from all three identities
# (Lucy's poster token, Evelyn's, the Claude connector), so the dedup read that
# guards the day's thread can't run and the trackers skipped the channel every
# morning — four days of incidents, two reports each. Megan 2026-08-18:
# "anything that's just precision management we can skip for now".
# drew came BACK 2026-09-28 in a new private channel,
# #precision-management-att-sales (C0C4YKN7QGJ), with Lucy a member (Megan:
# "reactivate his metrics and trackers to post in this channel").
#
# isaiah / #legacy-office-sales (C06ACH05BC6): Francia 2026-10-02 asked for
# Isaiah's morning trackers in #everforward-sales instead. That channel already
# gets the identical 9-board thread as khalil's org, so moving isaiah's row there
# would post the same boards twice — pausing his row IS the move. His office
# metrics thread is separate (office_metrics) and still goes to Legacy.
PAUSED_ORGS: dict[str, str] = {
    "isaiah": "moved to #everforward-sales (khalil's thread) — Francia 2026-10-02",
    # Carlos 2026-10-28 ("on the a players slack lets stop all of these").
    # Emptying its ORG_CHANNELS list was not enough: the org stayed in ORGS, so
    # every run counted #a-players-b2b as a channel that didn't land and
    # drop-tableau-screenshots opened each morning (10/29).
    "a_players": "stopped — Carlos 2026-10-28, all scheduled A-Players posts off",
}
for _paused_key in PAUSED_ORGS:
    ORG_CHANNELS.pop(_paused_key, None)
    ORG_EMAILS.pop(_paused_key, None)

# Recompute after the merge so a newly onboarded org is in ORGS (the run loops it
# and the Hub card lists it). No-op vs the line above when nothing was merged.
ORGS = list(ORG_CHANNELS) + [k for k in ORG_EMAILS
                             if k not in ORG_CHANNELS]


def tracker_ids_for(org: str, pages: list) -> list:
    """The tracker ids `org` posts, in post order. An ORG_TRACKERS selection wins
    (that IS the channel's whole feed + order); otherwise the default org-wide set
    = every tracker not marked opt_in_only. Unknown ids in a selection are dropped
    defensively so a typo can't crash the run — it just posts one fewer board."""
    have = {p["id"] for p in pages}
    sel = ORG_TRACKERS.get(org)
    if sel is not None:
        return [t for t in sel if t in have]
    from automations.tableau_screenshots import pages as _pages_mod
    keep = set(_pages_mod.default_ids())
    return [p["id"] for p in pages if p["id"] in keep]


def select_for_org(captures: list, pages: list, org: str) -> tuple:
    """Filter + order `captures` and `pages` down to what ORG actually posts.
    Shared by post_all and preview_dm so a preview shows EXACTLY the channel's
    real feed — same subset, same order — and the two can't drift. Returns
    (captures, pages, wanted_ids)."""
    wanted = tracker_ids_for(org, pages)
    wanted_set = set(wanted)
    caps = [c for c in captures if c[0]["id"] in wanted_set]
    pgs = [p for p in pages if p["id"] in wanted_set]
    # An ORG_TRACKERS selection IS its order; otherwise honor any ORG_ORDER
    # override (Carlos's B2B-first). Reorder header (pages) + replies (captures).
    order_ids = wanted if org in ORG_TRACKERS else ORG_ORDER.get(org)
    if order_ids:
        caps = _ordered(caps, lambda c: c[0]["id"], order_ids)
        pgs = _ordered(pgs, lambda p: p["id"], order_ids)
    return caps, pgs, wanted


def _ordered(items: list, id_of, order_ids: list[str] | None) -> list:
    """Reorder `items` by `order_ids` (tracker ids). Items whose id isn't listed
    keep their original relative order, appended after the listed ones (stable
    sort), so a partial order never drops or shuffles the rest."""
    if not order_ids:
        return list(items)
    rank = {tid: i for i, tid in enumerate(order_ids)}
    return sorted(items, key=lambda it: rank.get(id_of(it), len(order_ids)))


def is_email_org(org: str) -> bool:
    """True when this org is DELIVERED BY EMAIL and has no Slack channel at all."""
    return org in ORG_EMAILS


def emails_for(org: str) -> list:
    """Who receives this org's trackers. Set TABLEAU_TRACKERS_EMAIL_TO to a test
    address while building — the same safety valve TABLEAU_TRACKERS_CHANNEL_ID is
    for channels, so a build run can never reach a real owner's inbox."""
    override = os.environ.get("TABLEAU_TRACKERS_EMAIL_TO")
    if override:
        return [a.strip() for a in override.split(",") if a.strip()]
    return list(ORG_EMAILS.get(org, []))


def channels_for(org: str) -> list:
    """The channel id(s) this org posts into. Set TABLEAU_TRACKERS_CHANNEL_ID to a
    single scratch channel while building to keep every real channel safe (it
    overrides the whole list, for every org).

    [] for an EMAIL org — it has no channel, and the scratch-channel override must
    not turn it into one (a build run would then post an owner's boards into a
    Slack channel he isn't even in)."""
    if is_email_org(org):
        return []
    override = os.environ.get("TABLEAU_TRACKERS_CHANNEL_ID")
    if override:
        return [override]
    try:
        return list(ORG_CHANNELS[org])
    except KeyError:
        if org in PAUSED_ORGS:
            raise SystemExit(f"org {org!r} is PAUSED: {PAUSED_ORGS[org]}. "
                             f"Delete its entry in PAUSED_ORGS to resume.")
        raise SystemExit(f"unknown org {org!r}. known: {', '.join(ORGS)}")


TITLE_PREFIX = "Tableau Country Trackers"
# The pre-2026-07-14 title. Kept ONLY so find_thread_ts still recognises a thread
# posted under the old name (otherwise a same-day rerun would not find today's
# parent and would post a SECOND tracker thread into the channel). Retitled in
# place on the next touch; delete this once no live thread uses it.
_LEGACY_TITLE_PREFIX = "Alphalete Tableau Trackers"


def header_title(today: dt.date) -> str:
    """'Tableau Country Trackers 7/14/2026' (M/D/YYYY, matches Megan's spec)."""
    return f"{TITLE_PREFIX} {today.month}/{today.day}/{today.year}"


def _legacy_title(today: dt.date) -> str:
    return f"{_LEGACY_TITLE_PREFIX} {today.month}/{today.day}/{today.year}"


LATE_NOTE = "_(data lands ~7am — image posts then)_"

# A board held because its TABLEAU EXTRACT hasn't refreshed yet -- deliberately
# NOT the LATE_NOTE wording above. "~7am" is a promise we can only keep for Box,
# whose data genuinely lands then; a stale extract lands when Tableau lands, and
# a note that names a time the run can't hold is how a channel learns to ignore
# the note. Megan 2026-08-26: "let them know updated ones will be posted when
# it's updated."
STALE_LATE_NOTE = ("_(Tableau hasn't updated this one yet — the updated board "
                   "posts here as soon as it does)_")

# The one-line heads-up that goes under the thread title, in every channel, when
# boards are held for a behind Tableau. Says the two things an office actually
# needs: what they're looking at, and that nobody has to chase it.
STALE_NOTICE = ("Tableau is running behind — the boards below are waiting on it. "
                "The updated ones get posted right here as soon as Tableau "
                "refreshes; nothing to chase.")


UPDATED_TAG = "*UPDATED*"

# Images another report posts into this thread LATER in the day. Listed in the
# header so the channel knows they're coming (Eve 2026-11-21: no line or emoji
# for it). Per CHANNEL, not per org: only #alphalete-sales gets Raf's Country
# Sales by Campaign. The poster reacts to the parent with the same emoji when
# its image lands (program_daily_summary.post).
EXTRA_LINES = {
    "C068PH3RFSM": [   # #alphalete-sales
        {"react": "earth_americas", "title": "Country Sales by Campaign",
         "note": "_(posts later — ~10am CT)_"},
    ],
}


def extra_line(item: dict) -> str:
    """':earth_americas: Country Sales by Campaign  _(posts later — ~10am CT)_'"""
    return f":{item['react']}: {item['title']}  {item['note']}"


def header_text(pages: list, today: dt.date, pending_late=(), note: str = "",
                updated: bool = False, channel: str | None = None) -> str:
    """Bold dated title + one ':react: Title' line per tracker (parent message).

    A tracker id in `pending_late` gets a note after its name: it IS listed, in
    its normal order, but its image isn't in the thread yet (see pages.py `late`).
    Without the note a reader just sees a tracker with no image and assumes the
    automation broke — which is exactly the report we got. The catch-up run drops
    the note when it posts the image.

    `updated` APPENDS a bold *UPDATED* to the title line, so a corrected second
    thread is telling apart from the morning's at a glance (the whole reason to
    post one). `note` adds a free-text italic line under it — the "why".

    Both are strictly APPENDED: header_title() itself is never changed, because
    find_thread_ts matches today's parent on that exact string. Tagging the title
    in place would make a later retry miss the thread it just posted."""
    title = f"*{header_title(today)}*"
    if updated:
        title += f"  {UPDATED_TAG}"
    lines = [title]
    if note:
        lines.append(f"_{note}_")
    pending = set(pending_late or ())
    # Two different reasons a board can be pending, two different notes. Box is
    # late by schedule (LATE_NOTE, "~7am"); a board marked late at RUNTIME is one
    # the freshness gate held because Tableau is behind, and there is no honest
    # time to give it (STALE_LATE_NOTE).
    from automations.tableau_screenshots import pages as _pages_mod
    stale = set(_pages_mod.runtime_late_ids())
    lines.append("")
    lines += [f":{p['react']}: {p['title']}"
              + (f"  {STALE_LATE_NOTE if p['id'] in stale else LATE_NOTE}"
                 if p["id"] in pending else "")
              for p in pages]
    lines += [extra_line(x) for x in EXTRA_LINES.get(channel or "", [])]
    return "\n".join(lines)


def reply_caption(spec: dict, today: dt.date) -> str:
    """'*AT&T Internet Country Sales Tracker - Jul 4*' -- bold, name + date.
    A board sent while its extract is behind adds its note after the bold
    part; _reply_matches looks for the title + date only, so it still matches."""
    cap = f"*{spec['title']} - {today.strftime('%b')} {today.day}*"
    return f"{cap} {spec['caption_note']}" if spec.get("caption_note") else cap


# Carlos 2026-09-05 ("I don't like how long that message is"): channels where
# the parent is JUST the dated title — the per-tracker list posts as the
# thread's FIRST REPLY, and the late-note refresh edits that reply instead of
# the parent. His channel only, on purpose; everyone else keeps the full parent.
SHORT_HEADER_CHANNELS = {"C07J46MQNUX"}       # #alphalete-gp-sales (carlos_gp)


def _split_header(channel: str, pages: list, today: dt.date, pending_late=(),
                  note: str = "", updated: bool = False) -> tuple:
    """(parent_text, contents_text) for one channel. contents_text is '' for a
    normal channel — the parent then carries everything, exactly as before.
    Splits on the blank separator header_text emits between the title block
    (title + optional note) and the tracker lines."""
    full = header_text(pages, today, pending_late, note, updated, channel)
    if channel not in SHORT_HEADER_CHANNELS:
        return full, ""
    lines = full.split("\n")
    try:
        cut = lines.index("")
    except ValueError:                     # no separator -> nothing to split
        return full, ""
    return "\n".join(lines[:cut]), "\n".join(lines[cut + 1:])


def _update_contents_reply(client, channel: str, thread_ts: str,
                           contents: str) -> None:
    """Refresh a short-header thread's tracker-list reply (late notes etc.).

    The list reply is recognised as the first NON-FILE reply whose text is
    mostly ':emoji:'-led lines. A thread from before this deploy has no list
    reply — then one is posted, so the thread self-heals. Best-effort: the
    images matter more than the list."""
    try:
        rs = client.conversations_replies(channel=channel, ts=thread_ts,
                                          limit=100)
        for m in rs.get("messages", [])[1:]:
            if m.get("files"):
                continue
            txt = m.get("text") or ""
            body = [ln for ln in txt.split("\n") if ln.strip()]
            if body and sum(1 for ln in body if ln.startswith(":")) \
                    >= max(1, len(body) - 1):
                if _unescape(txt).strip() != contents.strip():
                    client.chat_update(channel=channel, ts=m["ts"],
                                       text=contents)
                return
        client.chat_postMessage(channel=channel, thread_ts=thread_ts,
                                text=contents)
    except Exception as e:  # noqa: BLE001
        print(f"  {channel}: tracker-list reply not refreshed "
              f"({type(e).__name__})", flush=True)


_LOCK_DIR = Path(__file__).resolve().parents[2] / "output" / "tableau_screenshots" / ".locks"


class _ChannelPostLock:
    """Serialize one channel's read-then-post for one day, across processes.

    WHY (2026-08-20). #ambient-sales-1 and #aeon-sales each got all EIGHT boards
    twice. The dedup below is read-then-write — it reads what today's thread
    already holds, decides, then posts — with nothing held in between. Two runs
    that overlap both read "not there yet" and both post, and the whole idea that
    posting twice is harmless quietly stops being true.

    The existing guard (mini_control._running_pids) only covers `lucy rerun`, and
    only on one machine — a scheduled job overlapping the orchestrator sails
    straight past it, which is what happened.

    Per CHANNEL per DAY on purpose: different channels still post in parallel,
    and the lock is held for one channel's read+post rather than a whole run.

    Best-effort by design. No fcntl (Windows), an unwritable lock dir, or a stale
    holder must never stop a report from posting — the failure we are preventing
    is cosmetic duplicates; the failure we must not cause is a silent no-post.
    Waits rather than skips: the second run should post what the first missed,
    not give up."""

    WAIT_S = 600.0
    POLL_S = 2.0

    def __init__(self, channel: str, today: dt.date, log=print):
        self.channel, self.today, self.log = channel, today, log
        self.fd = None

    def __enter__(self):
        try:
            import fcntl
        except ImportError:            # Windows — no flock, run unserialized
            return self
        try:
            _LOCK_DIR.mkdir(parents=True, exist_ok=True)
            path = _LOCK_DIR / "{}-{}.lock".format(self.channel,
                                                   self.today.isoformat())
            self.fd = os.open(str(path), os.O_CREAT | os.O_RDWR, 0o644)
        except Exception:              # noqa: BLE001 — never block a post
            self.fd = None
            return self
        start, waited = time.monotonic(), False
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if waited:
                    self.log("  {}: another run finished — posting now"
                             .format(self.channel))
                return self
            except OSError:
                if time.monotonic() - start >= self.WAIT_S:
                    self.log("  ⚠ {}: another run has held this channel for "
                             "{:.0f}s — posting anyway (duplicates possible)"
                             .format(self.channel, self.WAIT_S))
                    return self
                if not waited:
                    waited = True
                    self.log("  {}: another run is posting to this channel — "
                             "waiting for it to finish (avoids a double post)"
                             .format(self.channel))
                time.sleep(self.POLL_S)

    def __exit__(self, *exc):
        if self.fd is None:
            return False
        try:
            import fcntl
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        except Exception:              # noqa: BLE001
            pass
        try:
            os.close(self.fd)
        except Exception:              # noqa: BLE001
            pass
        return False


class DedupReadUnavailable(Exception):
    """ONE channel's "what's already posted today?" read failed.

    Every post into a channel starts with a READ — conversations.history to find
    today's parent, conversations.replies to see which images are already under
    it. That read is the whole dedup: without it we cannot tell "today's thread is
    already there" from "nothing posted yet", and posting blind would create a
    SECOND tracker thread in the channel (and a third, and a fourth — the
    orchestrator retries a failed run up to MAX_RUN_RETRIES).

    So a failed read is neither "posted" nor "safe to post": it's UNKNOWN. Raised
    here, caught per-channel in post_all, and reported as a SOFT miss —
    ok=False (Hub flags it, the manifest alert fires) but exit 0, so one channel
    we can't read never drags the other ~14 that posted fine into a hard failure.
    2026-08-13: #precisionmanagement-nds-sales (drew) failed conversations.history
    on the Box catch-up and took the whole run to exit 1 with 14/15 orgs posted.
    """

    def __init__(self, channel: str, err: str, method: str = ""):
        self.channel, self.err, self.method = channel, err, method
        super().__init__(f"{channel}: {method or 'read'} failed ({err})")


def _slack_err(e) -> str:
    """The Slack error CODE from an exception — 'not_in_channel', 'ratelimited',
    'channel_not_found' — instead of the ~900-char SlackApiError repr.

    WHY (2026-08-13): the truncated log line read
    `SlackApiError: The request to the Slack API failed. (url: .../conversations
    .history) The server responded with: {'ok'...` — every byte that says WHAT
    went wrong sat past our own `str(e)[:120]` cut, so the failure was
    undiagnosable from the log. Non-Slack exceptions fall back to Type: message."""
    resp = getattr(e, "response", None)
    code = ""
    if resp is not None:
        try:
            code = resp.get("error") or ""
        except Exception:                                   # noqa: BLE001
            code = ""
    if not code:
        return f"{type(e).__name__}: {str(e)[:100]}"
    bits = [code]
    status = getattr(resp, "status_code", None)
    if status:
        bits.append(f"HTTP {status}")
    for key in ("needed", "provided"):
        try:
            val = resp.get(key)
        except Exception:                                   # noqa: BLE001
            val = None
        if val:
            bits.append(f"{key}={val}")
    return f"{code} ({', '.join(bits[1:])})" if len(bits) > 1 else code


# Transport-level failures: the request never reached Slack, so there is no
# error code and nothing was read. A TLS handshake timeout, a dropped
# connection, a DNS blip — none of them say anything about the CHANNEL, and the
# next attempt seconds later normally just works. 2026-09-17: #palace-sales
# dropped out of the settle passes on
# `URLError: <urlopen error _ssl.c:1112: The handshake operation timed out>`,
# and the run skipped the channel exactly as if Lucy had been thrown out of it.
_TRANSIENT_TRANSPORT = (urllib.error.URLError,   # the ssl handshake timeout
                        socket.timeout,
                        TimeoutError,
                        ConnectionError,
                        ssl.SSLError,
                        http.client.HTTPException)

# Waiting out a DEAD network 18 channels deep would blow the run's 45-minute
# timeout and get the run KILLED mid-thread — strictly worse than today's fast,
# clean soft miss. So the whole process shares one small budget: enough for a
# handful of blips, never enough to sit out an outage. Spent, transport errors
# degrade to a soft miss immediately, exactly as they did before.
TRANSPORT_RETRY_BUDGET = 8
TRANSPORT_BACKOFF_S = (3, 8)         # one pause per extra attempt

_transport_retries_left = TRANSPORT_RETRY_BUDGET


def reset_transport_budget():
    """Fresh budget — called at the start of a run (and by the tests)."""
    global _transport_retries_left
    _transport_retries_left = TRANSPORT_RETRY_BUDGET


_HIGHLIGHTER = None


def highlighter():
    """The run's one Highlighter (Eco list read once, Claude asked once per
    image). See highlight.py."""
    global _HIGHLIGHTER
    if _HIGHLIGHTER is None:
        from automations.tableau_screenshots.highlight import Highlighter
        _HIGHLIGHTER = Highlighter()
    return _HIGHLIGHTER


def _upload_with_retry(client, channel: str, thread_ts: str, png, spec: dict, today):
    """files_upload_v2 for one image, retried on a TRANSPORT failure.

    2026-11-06, #vp-sales (Nigel's first day): all nine images were captured,
    the thread was cleared for a re-post, and the FIRST upload died on
    `timeout: The read operation timed out` (socket.timeout — a big PNG over a
    slow moment). That one exception failed the whole org: 0 of 9 posted, a
    section-drop incident, and the by-hand rerun minutes later just worked.
    Same rule as _read_with_retry: a call that never got an answer gets another
    go while the run's transport budget lasts; a real Slack error does not."""
    global _transport_retries_left
    # An owner's own channel gets the copy with THEIR row in yellow
    # (Rafael + Megan 2026-11-12). Same filename + caption as the plain image, so
    # posted_ids / dedupe / --replace see no difference. Never raises: any
    # trouble hands back the plain png.
    src = highlighter().png_for(channel, png, spec)
    attempt = 0
    while True:
        attempt += 1
        try:
            return client.files_upload_v2(
                channel=channel, thread_ts=thread_ts, file=str(src),
                filename=Path(png).name, initial_comment=reply_caption(spec, today))
        except _TRANSIENT_TRANSPORT as e:
            if attempt > 2 or _transport_retries_left <= 0:
                raise
            _transport_retries_left -= 1
            pause = TRANSPORT_BACKOFF_S[min(attempt - 1, len(TRANSPORT_BACKOFF_S) - 1)]
            print(f"  {channel}: upload of {spec['id']} hit a transport error "
                  f"({type(e).__name__}: {str(e)[:60]}) — retrying in {pause}s "
                  f"({_transport_retries_left} retries left this run)", flush=True)
            time.sleep(pause)


def _read_with_retry(call, chan: str, method: str, **kwargs):
    """Run a Slack READ (history/replies), retrying a `ratelimited` answer ONCE
    and a TRANSPORT failure up to twice.

    Slack's own Retry-After is honored (capped at 30s so a rate-limited channel
    can't stall the whole run). A transport failure — no Slack error code,
    because the call never got an answer — backs off a few seconds and tries
    again, while the run-wide budget lasts.

    Anything else (a real Slack code: not_in_channel, channel_not_found), a
    second 429, a third transport failure, or an exhausted budget becomes a
    DedupReadUnavailable naming the exact error, so the caller can degrade that
    ONE channel instead of failing the run."""
    global _transport_retries_left
    attempt = 0
    while True:
        attempt += 1
        try:
            return call(**kwargs)
        except Exception as e:                              # noqa: BLE001
            err = _slack_err(e)
            resp = getattr(e, "response", None)
            if attempt == 1 and err.startswith("ratelimited"):
                try:
                    retry_after = int(
                        (resp.headers or {}).get("Retry-After") or 5)
                except Exception:                           # noqa: BLE001
                    retry_after = 5
                retry_after = max(1, min(retry_after, 30))
                print(f"  {chan}: {method} rate-limited — waiting "
                      f"{retry_after}s and retrying once", flush=True)
                time.sleep(retry_after)
                continue
            # A Slack API error carries a code and is NOT retried here: an
            # answer from Slack is an answer, and repeating it wastes the run's
            # clock. Only a call that never landed gets another go.
            if (resp is None
                    and isinstance(e, _TRANSIENT_TRANSPORT)
                    and attempt <= len(TRANSPORT_BACKOFF_S)
                    and _transport_retries_left > 0):
                _transport_retries_left -= 1
                pause = TRANSPORT_BACKOFF_S[attempt - 1]
                print(f"  {chan}: {method} never reached Slack ({err}) — "
                      f"waiting {pause}s and retrying "
                      f"({_transport_retries_left} retries left this run)",
                      flush=True)
                time.sleep(pause)
                continue
            raise DedupReadUnavailable(chan, err, method) from e


def find_thread_ts(client, channel: str, today: dt.date):
    """(ts, is_legacy) of today's tracker parent in `channel`, or (None, False).

    Matches the CURRENT title first, then the legacy one — a thread posted this
    morning under the old name must still be found, or a rerun would post a
    second tracker thread into the same channel.

    Raises DedupReadUnavailable if the history read itself fails — "I couldn't
    look" must never be mistaken for "there's no thread today", which would post
    a duplicate."""
    oldest = dt.datetime.combine(today, dt.time.min).timestamp()
    title, legacy = header_title(today), _legacy_title(today)
    resp = _read_with_retry(client.conversations_history, channel,
                            "conversations.history",
                            channel=channel, oldest=str(oldest), limit=200)
    msgs = resp.get("messages", [])
    for msg in msgs:
        if title in (msg.get("text", "") or ""):
            return (msg.get("thread_ts") or msg.get("ts")), False
    for msg in msgs:
        if legacy in (msg.get("text", "") or ""):
            return (msg.get("thread_ts") or msg.get("ts")), True
    return None, False


def find_today_threads(client, channel: str, today: dt.date) -> list:
    """EVERY tracker parent posted in `channel` today (current or legacy title),
    newest first. [] = no thread today.

    find_thread_ts returns only the newest, which is right for POSTING (a rerun
    must land in the latest thread). It is wrong for COUNTING: a `--new-thread`
    rerun posts an *UPDATED* parent that may carry just the one board it re-ran,
    while the other eight sit in the morning thread. 2026-09-18: the 08:49 Box
    rerun opened an UPDATED thread with only Box, and the 14:45 audit, reading
    that one, reported 8 boards "missing from ALL channels" that were all in the
    04:47 thread.

    Raises DedupReadUnavailable if the history read fails, same as find_thread_ts."""
    oldest = dt.datetime.combine(today, dt.time.min).timestamp()
    titles = (header_title(today), _legacy_title(today))
    resp = _read_with_retry(client.conversations_history, channel,
                            "conversations.history",
                            channel=channel, oldest=str(oldest), limit=200)
    out = []
    for msg in resp.get("messages", []):
        text = msg.get("text", "") or ""
        if any(t in text for t in titles):
            ts = msg.get("thread_ts") or msg.get("ts")
            if ts not in out:
                out.append(ts)
    return out


def find_today_tombstones(client, channel: str, today: dt.date) -> list:
    """Every DELETED thread parent from today in `channel` that still has
    replies, newest first. [] = nothing was deleted.

    A deleted parent leaves a `subtype: "tombstone"` message reading "This
    message was deleted." — the header title is GONE, so a tombstone can never be
    matched the way find_today_threads matches a live parent. It is returned on
    the weaker signal (a tombstone from today that still has replies) and the
    CALLER decides whether it was ours, by reading its replies for our captions
    (posted_ids). Anything else deleted in the channel contributes no board ids
    and drops out on its own.

    WHY (2026-09-20, #ambient-sales-1). Both of the day's tracker parents were
    deleted in the channel — the 06:49 one within 16 minutes, which is why the
    07:05 Box run could not find it and opened a second parent, which was then
    deleted too. All nine board images stayed put, orphaned under the tombstones.
    find_today_threads correctly returned [], and reconcile_posted reported "no
    tracker thread at all today" — the exact words it uses when a capture run
    dies and NOTHING is posted anywhere. Those two mornings need opposite fixes
    (re-post a parent vs. re-run the capture on a cold session), so they must
    never read alike.

    Raises DedupReadUnavailable if the history read fails, same as the others."""
    oldest = dt.datetime.combine(today, dt.time.min).timestamp()
    resp = _read_with_retry(client.conversations_history, channel,
                            "conversations.history",
                            channel=channel, oldest=str(oldest), limit=200)
    out = []
    for msg in resp.get("messages", []):
        if msg.get("subtype") != "tombstone":
            continue
        if not msg.get("reply_count"):
            continue                      # deleted and empty — nothing survived
        ts = msg.get("thread_ts") or msg.get("ts")
        if ts and ts not in out:
            out.append(ts)
    return out


def ensure_thread(client, channel: str, pages: list, today: dt.date,
                  pending_late=(), *, new_thread: bool = False,
                  note: str = "", updated: bool = False) -> dict:
    """Find today's tracker parent in `channel` or create it (bold header, Lucy).
    A parent still carrying the legacy title is RETITLED in place, so today's
    thread ends up reading the same as every other channel's.

    `new_thread=True` SKIPS the lookup and always posts a fresh parent, so the
    day gets a SECOND thread. Needed when the morning thread went out on stale
    Tableau data: the find-or-create dedup exists to stop an accidental double
    post, and this is the deliberate one. The earlier thread is left completely
    untouched — nothing is edited, nothing is deleted. Future same-day runs find
    the NEW parent, because conversations_history returns newest-first and
    find_thread_ts takes the first title match."""
    if not new_thread:
        ts, is_legacy = find_thread_ts(client, channel, today)
        if ts:
            if is_legacy:
                try:
                    client.chat_update(channel=channel, ts=ts,
                                       text=header_text(pages, today, pending_late,
                                                        channel=channel))
                    print(f"  {channel}: retitled today's parent → {header_title(today)}",
                          flush=True)
                except Exception as e:
                    print(f"  {channel}: retitle skipped ({type(e).__name__})", flush=True)
            return {"thread_ts": ts, "created": False}
    else:
        print(f"  {channel}: --new-thread — posting a SECOND thread for today; "
              f"the existing one is left untouched", flush=True)
    parent, contents = _split_header(channel, pages, today, pending_late,
                                     note, updated)
    resp = client.chat_postMessage(channel=channel, text=parent)
    if channel in SHORT_HEADER_CHANNELS:   # Carlos 2026-10-22: pin his morning set
        from automations.shared.slack_metrics_post import pin_message
        pin_message(client, channel, resp.get("ts"), log=print)
    if contents:
        # Short-header channel: the tracker list is the thread's first reply.
        try:
            client.chat_postMessage(channel=channel,
                                    thread_ts=resp.get("ts"), text=contents)
        except Exception as e:  # noqa: BLE001
            print(f"  {channel}: tracker-list reply failed "
                  f"({type(e).__name__})", flush=True)
    return {"thread_ts": resp.get("ts"), "created": True}


def _unescape(text: str) -> str:
    """Slack stores message text HTML-escaped, so the caption we sent as
    'AT&T Internet Country Sales Tracker' reads back as 'AT&amp;T ...'. Verified
    against the live 2026-07-16 thread: 4 of the 8 titles contain '&', and a raw
    comparison missed every one of them. Slack escapes only these three."""
    return (text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))


def _reply_matches(msg: dict, spec: dict, today: dt.date) -> bool:
    """Is this thread reply the image for `spec`? Matched on the caption text OR
    the attached filename -- both are derived from the tracker's title, and either
    alone is enough. Two signals because Slack does not guarantee `initial_comment`
    survives as the file-share message's `text` in every upload path; a false
    negative here would re-post a duplicate image."""
    needle = f"{spec['title']} - {today.strftime('%b')} {today.day}"
    if needle in _unescape(msg.get("text") or ""):
        return True
    want = f"{_sanitize_title(spec['title'])}.png"
    return any((f.get("name") or "") == want for f in (msg.get("files") or []))


def _sanitize_title(name: str) -> str:
    """Mirror of capture._sanitize (the PNG filename), imported lazily to keep
    this module free of the capture/browser stack."""
    from automations.tableau_screenshots.capture import _sanitize
    return _sanitize(name)


def _image_replies(client, channel: str, thread_ts: str) -> list:
    # Same rule as find_thread_ts: a failed read is UNKNOWN, not "no images yet".
    resp = _read_with_retry(client.conversations_replies, channel,
                            "conversations.replies",
                            channel=channel, ts=thread_ts, limit=200)
    return [m for m in resp.get("messages", [])
            if m.get("ts") != thread_ts and m.get("files")]


def posted_ids(client, channel: str, thread_ts: str, pages: list,
               today: dt.date) -> set:
    """Tracker ids that ALREADY have an image reply under today's parent.

    Identity, not arithmetic. The old check compared a COUNT of replies to the
    number of images being posted, which silently skipped any run that posts a
    subset: the Box catch-up posts 1 image into a thread that already holds 7, and
    `7 >= 1` read as "already done" -- Box would never have posted."""
    msgs = _image_replies(client, channel, thread_ts)
    return {p["id"] for p in pages
            if any(_reply_matches(m, p, today) for m in msgs)}


def delete_image_replies(client, channel: str, thread_ts: str, pages: list,
                         today: dt.date, only_ids=None) -> int:
    """Delete the IMAGE replies under today's parent (the parent itself is never
    touched, so the thread link + its reactions survive). Used by --replace to
    re-post a corrected set of images IN ORDER: Slack appends replies, so a single
    re-upload would land at the bottom instead of in its header position.

    SCOPED by `only_ids` (default: only what this run is re-posting). A blanket
    wipe would delete a LATE tracker's image too -- the morning report's retry
    runs `--orgs X --replace` with only its own 7 boards, so after Box has landed
    an unscoped delete would take Box out and never put it back. An unrecognised
    reply (hand-posted, or a tracker since removed from pages.py) is left alone."""
    want = set(only_ids) if only_ids is not None else {p["id"] for p in pages}
    by_id_ = {p["id"]: p for p in pages}
    deleted = 0
    for msg in _image_replies(client, channel, thread_ts):
        spec = next((by_id_[i] for i in want
                     if i in by_id_ and _reply_matches(msg, by_id_[i], today)), None)
        if spec is None:
            continue
        for f in msg.get("files") or []:
            try:
                client.files_delete(file=f["id"])
            except Exception:
                pass          # already gone, or removed with the message
        try:
            client.chat_delete(channel=channel, ts=msg["ts"])
            deleted += 1
        except Exception:
            pass              # files_delete can take the message with it
    return deleted


def _post_to_channel(client, channel: str, captures: list, pages: list,
                     today: dt.date, replace: bool = False,
                     late_all=(), *, new_thread: bool = False,
                     note: str = "", updated: bool = False) -> dict:
    """Serialized entry point — see _post_to_channel_unlocked for the work.

    The lock is held across the WHOLE read-then-post, because that pair is the
    thing that has to be atomic: the dedup reads the thread, decides what is
    missing, and posts. Split those across two overlapping runs and both decide
    "missing" and both post (2026-08-20: 8 boards twice in two channels)."""
    with _ChannelPostLock(channel, today):
        return _post_to_channel_unlocked(
            client, channel, captures, pages, today, replace, late_all,
            new_thread=new_thread, note=note, updated=updated)


def _post_to_channel_unlocked(client, channel: str, captures: list, pages: list,
                              today: dt.date, replace: bool = False,
                              late_all=(), *, new_thread: bool = False,
                              note: str = "", updated: bool = False) -> dict:
    """Ensure the parent + post every image reply (with parent reaction) in one
    channel. A failure in one channel is caught by the caller so the others still
    post.

    IDEMPOTENT — posting the same day twice must not duplicate. This matters
    because a partial run exits non-zero and the ORCHESTRATOR RETRIES IT (up to
    MAX_RUN_RETRIES): without this, every retry would append another set of images
    to the channels that already succeeded, so healing one broken channel would
    trash the healthy ones. Scoped to THIS RUN'S trackers (`captures`) — a run
    never reads or touches a reply for a tracker it isn't posting:
      this run's trackers all present -> SKIP (ok, nothing posted)
      some present, some missing      -> clear THIS RUN'S + re-post them in order
      none present                    -> post
      replace=True                    -> always clear THIS RUN'S + re-post in order

    "Clear + re-post" rather than "append the missing" is deliberate: Slack appends
    replies, so topping up a half-finished set would leave the images out of header
    order. The clear is scoped by tracker id, so a LATE tracker already sitting in
    the thread survives a morning-batch retry.
    """
    mine = [spec["id"] for spec, _ in captures]
    # Late trackers this run ISN'T posting are the ones still owed — that's both
    # the note a fresh header carries AND, after a late run posts, what's left.
    pending_late = [i for i in (late_all or []) if i not in set(mine)]
    thread = ensure_thread(client, channel, pages, today, pending_late,
                           new_thread=new_thread, note=note, updated=updated)
    thread_ts = thread["thread_ts"]
    removed = 0
    already = (set() if thread["created"]
               else posted_ids(client, channel, thread_ts, pages, today))
    have = already & set(mine)
    if not replace and captures and len(have) == len(mine):
        print(f"  {channel}: already has today's {len(have)} image(s) for this "
              f"run — skipping (nothing re-posted)", flush=True)
        # present_ids = every tracker already in today's thread (the full posted
        # set, not just this run's `mine`), so the caller can tell a board that's
        # genuinely absent from one that a prior run already delivered.
        return {"channel": channel, "thread_ts": thread_ts, "created": False,
                "posted": [], "removed": 0, "skipped": True, "ok": True,
                "present_ids": sorted(already)}
    if (replace or have) and not thread["created"]:
        removed = delete_image_replies(client, channel, thread_ts, pages, today,
                                       only_ids=mine)
        if removed:
            why = "replacing" if replace else "healing a partial set"
            print(f"  {channel}: cleared {removed} old image reply(ies) ({why})",
                  flush=True)
    results = []
    for spec, png in captures:
        up = _upload_with_retry(client, channel, thread_ts, png, spec, today)
        out = {"id": spec["id"], "ok": up.get("ok"),
               "file": (up.get("file") or {}).get("id")}
        try:
            r = client.reactions_add(
                channel=channel, timestamp=thread_ts, name=spec["react"])
            out["reaction_ok"] = r.get("ok")
        except Exception as e:
            out["reaction_warning"] = str(e)[:80]
        results.append(out)
        # Slack posts a large file's message LATER than a small one uploaded
        # after it, so images land out of header order. Pause so each image's
        # message posts before the next upload starts (keeps them in order).
        time.sleep(3)
    # A late tracker just landed -> drop its "(data lands ~7am)" note from the
    # header, so the thread stops advertising something it's already delivered.
    # Best-effort: the image is what matters, and a stale note beats a failed run.
    # `updated` on an EXISTING thread re-renders the header too, so a same-day
    # fix (--replace --updated) tags the morning parent instead of only a new
    # one (Megan 2026-10-01: NDS + Fiber went out half-loaded, re-posted in place
    # with the header marked UPDATED). Boards already in the thread are never
    # "still coming" -- without `already`, a NDS-only rerun would re-promise Box.
    if not thread["created"] and ((set(mine) & set(late_all or ())) or updated):
        try:
            still_owed = [i for i in pending_late if i not in already]
            parent, contents = _split_header(channel, pages, today,
                                             still_owed, note, updated)
            if contents:
                # Short-header channel: the list (and its late notes) lives in
                # the thread's first reply — refresh that, not the parent.
                _update_contents_reply(client, channel, thread_ts, contents)
            if not contents or updated:
                client.chat_update(channel=channel, ts=thread_ts, text=parent)
        except Exception as e:  # noqa: BLE001
            print(f"  {channel}: header note not cleared ({type(e).__name__}) — "
                  f"image posted fine", flush=True)
    # present_ids = what's in the thread AFTER this run: the boards already there
    # that we did NOT clear, plus the ones we just posted successfully. Lets the
    # caller distinguish a genuinely-absent board from one already delivered.
    present = (already - set(mine)) | {r["id"] for r in results if r.get("ok")}
    return {"channel": channel, "thread_ts": thread_ts,
            "created": thread["created"], "posted": results, "removed": removed,
            "skipped": False,
            "ok": all(r.get("ok") for r in results) if results else False,
            "present_ids": sorted(present)}


def _preview_into(client, channel: str, captures: list, pages: list,
                  today: dt.date, *, label: str | None = None) -> dict:
    """Post the PREVIEW thread (banner header + image replies) into one DM/MPIM.

    `label` names the channel(s) this preview is FOR (e.g. '#domin8-b2b-sales'),
    so the banner can't claim it's for a channel it isn't — a scoped preview must
    say exactly which channel it mirrors, or a reader thinks another channel is
    about to change (Megan 2026-07-23)."""
    where = f"to {label}" if label else "to its channel(s)"
    banner = (f"*(PREVIEW — this is what will post {where}; nothing has been "
              "posted to the channels yet.)*\n\n")
    hdr = client.chat_postMessage(channel=channel,
                                  text=banner + header_text(pages, today))
    ts = hdr["ts"]
    posted = []
    for spec, png in captures:
        up = client.files_upload_v2(
            channel=channel, thread_ts=ts, file=str(png),
            filename=Path(png).name, initial_comment=reply_caption(spec, today))
        posted.append({"id": spec["id"], "ok": up.get("ok")})
        # Same ordering guard as the live post (_post_to_channel): Slack posts a
        # big file's message LATER than a small one uploaded after it, so without
        # this pause the replies land out of header order — which is exactly what
        # the first Domin8 preview showed (Megan 2026-07-23).
        time.sleep(3)
    return {"channel": channel, "thread_ts": ts, "posted": posted,
            "ok": all(p.get("ok") for p in posted) if posted else False}


def preview_dm(captures: list, pages: list, users: list,
               today: dt.date | None = None, *, dry_run: bool = False,
               org: str | None = None) -> dict:
    """DM the thread (header + real image replies) to `users` for review, posting
    NOTHING to the channels. Tries one group DM (both people in one thread); falls
    back to an individual DM each if the workspace blocks MPIMs. Sent AS Lucy (the
    identity that will post for real).

    `org` scopes the preview to that channel's real feed (same subset + order as
    the live post) — so previewing #domin8-b2b-sales DMs just its 3 boards, not
    all of them. Omit to preview the full captured set."""
    today = today or dt.date.today()
    # The banner must name the channel(s) this preview is FOR — the org's label
    # when scoped, else the default org's (which is what an unscoped preview
    # mirrors). Never a hardcoded channel (Megan 2026-07-23: a domin8 preview that
    # said "#alphalete-sales" read as though alphalete's post was changing).
    label = ORG_LABEL.get(org or DEFAULT_ORG)
    if org is not None:
        captures, pages, _ = select_for_org(captures, pages, org)
        # Preview what that owner's channel will really get, yellow row and all.
        hl = highlighter()
        owner = hl.owner_for_org(org)
        if owner and not dry_run:
            captures = [(s, hl.png_for_owner(owner, p, s)) for s, p in captures]
    if dry_run:
        return {"dry_run": True, "to_users": users, "label": label,
                "header": header_text(pages, today),
                "replies": [{"file": Path(p).name,
                             "caption": reply_caption(s, today)}
                            for s, p in captures]}
    # Use the USER token (_client) -- on the mini that's Lucy, and it's the token
    # rashad_metrics' review run already uses to DM Megan + Raf (the bot token
    # isn't installed on the mini).
    client = smp._client()
    user_ids = [smp._resolve_user_id(client, u) for u in users]
    try:
        channel = client.conversations_open(
            users=",".join(user_ids))["channel"]["id"]
        res = _preview_into(client, channel, captures, pages, today, label=label)
        return {"ok": res["ok"], "mode": "group_dm", "user_ids": user_ids,
                **res}
    except Exception as e:
        print(f"  group DM unavailable ({type(e).__name__}) — DMing each "
              f"individually.", flush=True)
        results = []
        for uid in user_ids:
            ch = client.conversations_open(users=uid)["channel"]["id"]
            results.append(_preview_into(client, ch, captures, pages, today,
                                         label=label))
        return {"ok": all(r["ok"] for r in results), "mode": "individual_dms",
                "user_ids": user_ids, "results": results}


def retitle_today(pages: list, today: dt.date | None = None,
                  *, org: str = DEFAULT_ORG) -> dict:
    """Rename today's ALREADY-POSTED parent to the current title, touching nothing
    else. For the day the title changes: the images under the old thread are fine,
    so re-posting them just to fix the header would churn every reply's timestamp.
    Never creates a thread; a no-op if today's parent is already current."""
    today = today or dt.date.today()
    client = smp._client()
    out = []
    for channel in channels_for(org):
        try:
            ts, is_legacy = find_thread_ts(client, channel, today)
        except DedupReadUnavailable as e:   # one unreadable channel, not a crash
            out.append({"channel": channel,
                        "status": f"SKIPPED — {e.method} failed ({e.err})"})
            continue
        if not ts:
            out.append({"channel": channel, "status": "no thread today"})
            continue
        if not is_legacy:
            out.append({"channel": channel, "status": "already current"})
            continue
        try:
            # Keep the "still coming" note on any late tracker whose image isn't
            # in the thread yet — a retitle must not quietly promise it landed.
            from automations.tableau_screenshots import pages as _pages_mod
            done = posted_ids(client, channel, ts, pages, today)
            pending_late = [i for i in _pages_mod.late_ids() if i not in done]
            client.chat_update(channel=channel, ts=ts,
                               text=header_text(pages, today, pending_late,
                                                channel=channel))
            out.append({"channel": channel, "status": "retitled", "ts": ts})
        except Exception as e:
            out.append({"channel": channel,
                        "status": f"FAILED {type(e).__name__}: {str(e)[:80]}"})
    return {"org": org, "results": out}


def _parent_text(client, channel: str, ts: str) -> str:
    """The live text of one message, or "" if it can't be read. Used to carry
    forward what the header already says (the *UPDATED* tag) instead of assuming."""
    try:
        resp = _read_with_retry(client.conversations_history, channel,
                                "conversations.history", channel=channel,
                                latest=ts, oldest=ts, inclusive=True, limit=1)
        msgs = resp.get("messages", [])
        return (msgs[0].get("text") or "") if msgs else ""
    except Exception:                       # noqa: BLE001 — a note is not worth a crash
        return ""


def annotate_today(pages: list, today: dt.date | None = None,
                   *, org: str = DEFAULT_ORG, note: str = STALE_NOTICE,
                   dry_run: bool = False) -> dict:
    """Put ONE italic heads-up line under today's already-posted thread title, in
    every channel this org posts into. Nothing is captured, posted or deleted —
    the parent is edited in place.

    Megan 2026-08-26, the morning Tableau was behind: "can we post in every
    channel letting them know updated ones will be posted when it's updated."
    A line edited into the header beats a new message: the offices are already
    looking at that thread all morning, and a separate post would leave two
    places to check and two things to scroll past.

    The board lines are re-rendered, so a board that still isn't in the thread
    keeps its "still coming" note — and gets the Tableau wording rather than the
    "~7am" one if the freshness gate held it (STALE_LATE_NOTE). Only a LATE board
    is ever annotated as still coming, exactly as in retitle_today: a board that
    merely failed to capture must not be promised.

    An *UPDATED* tag already on the header is read back off the live parent and
    carried forward, never assumed — dropping it would make a corrected thread
    read like the morning's wrong one.

    No thread today → reported, never created. This annotates what already went
    out; it is not a way to put a tracker thread with no trackers into a channel."""
    today = today or dt.date.today()
    from automations.tableau_screenshots import pages as _pages_mod
    _, pages_org, _wanted = select_for_org([], pages, org)

    if dry_run:
        preview_pending = [p["id"] for p in pages_org if _pages_mod.is_late(p)]
        return {"org": org, "dry_run": True, "note": note,
                "channels": list(channels_for(org)),
                "header": header_text(pages_org, today, preview_pending, note)}

    client = smp._client()
    out = []
    for channel in channels_for(org):
        try:
            ts, _is_legacy = find_thread_ts(client, channel, today)
        except DedupReadUnavailable as e:    # one unreadable channel, not a crash
            out.append({"channel": channel,
                        "status": f"SKIPPED — {e.method} failed ({e.err})"})
            continue
        if not ts:
            out.append({"channel": channel, "status": "no thread today"})
            continue
        try:
            done = posted_ids(client, channel, ts, pages_org, today)
            pending = [p["id"] for p in pages_org
                       if _pages_mod.is_late(p) and p["id"] not in done]
            updated = UPDATED_TAG in _parent_text(client, channel, ts)
            client.chat_update(
                channel=channel, ts=ts,
                text=header_text(pages_org, today, pending, note, updated,
                                 channel))
            out.append({"channel": channel, "status": "annotated", "ts": ts,
                        "pending": pending})
        except Exception as e:               # noqa: BLE001 — one channel, not the run
            # _slack_err, not str(e)[:80] — the SlackApiError repr buries the one
            # word that says which fix is needed past any sane truncation (the
            # 2026-08-13 lesson). The code that bites here is cant_update_message:
            # a token can only edit messages IT posted, and the tracker threads
            # are posted by Lucy. Run from a laptop, every channel fails that way.
            code = _slack_err(e)
            if "cant_update_message" in code:
                code += (" — this machine's token didn't post that thread; run "
                         "the notice on the machine that posts the trackers")
            out.append({"channel": channel, "status": f"FAILED {code}"})
    return {"org": org, "note": note, "results": out}


def _email_all(captures: list, pages: list, today: dt.date, *, org: str,
               pending_late=(), note: str = "", updated: bool = False,
               resend: bool = False) -> dict:
    """Mail this org's captured trackers as ONE message.

    Returns post_all's channel-result shape with the recipient list standing in
    for the channel, so every caller (run.py's summary, the manifest, the Hub
    card) reads it without knowing email exists.

    A LATE board still owed is named in the intro exactly as it is in the thread
    header — the catch-up run sends its own mail when the extract lands, and
    without the line the first mail looks like the complete day.

    ONE ATTACHMENT PER BOARD (Megan 2026-09-13). These are the country trackers:
    3400px wide and denser than any other board we send. Inline they are painted
    into a ~1200px mail column, which is the same crush the Slack thread avoids by
    letting you click an image open. An attachment IS that click — the file opens
    at full size in whatever the reader already uses to look at pictures. The mail
    body becomes the index of what arrived.
    """
    from automations.shared import report_email as _mail
    to = emails_for(org)
    label = ORG_LABEL.get(org, org)
    if not to:
        return {"ok": False, "org": org,
                "channels": [{"channel": label, "ok": False, "soft": True,
                              "error": f"{org} has no recipients — nothing sent"}]}

    # ONLY WHAT THIS ORG HAS NOT ALREADY BEEN MAILED TODAY. The catch-up run for
    # a late board (Box) carries the whole day's captures, not just the late one,
    # so without this it re-sends every tracker alongside it — see _emailed_path.
    # `resend` is the deliberate escape hatch: --replace / updated=True means
    # "this REPLACES what went earlier", which is a re-send on purpose.
    if not resend:
        already = _emailed_today(org, today)
        fresh = [(spec, path) for spec, path in captures
                 if spec.get("id") not in already]
        if not fresh:
            return {"ok": True, "skipped": True, "no_op": True, "org": org,
                    "channels": [],
                    "reason": (f"every board in this run was already emailed to "
                               f"{label} today — not sending a duplicate set")}
        captures = fresh

    # The owner's own row in yellow, same as their Slack channel would get.
    hl = highlighter()
    owner = hl.owner_for_org(org)
    if owner:
        captures = [(s, hl.png_for_owner(owner, p, s)) for s, p in captures]
    blocks, ids = [], []
    for spec, path in captures:
        # reply_caption is the thread's wording; reused so the mail and the Slack
        # channels never describe the same board two different ways. The bold
        # asterisks are Slack markup, not text.
        blocks.append((reply_caption(spec, today).replace("*", ""), path))
        ids.append(spec["id"])
    for pid in pending_late:
        spec = _by_id_safe(pid, pages)
        blocks.append((f"{spec.get('title', pid)} — data lands later this "
                       f"morning; it comes in a follow-up email.", None, 0, "note"))

    intro = ""
    if note:
        intro += f'<div style="padding:0 0 10px">{note}</div>'
    if updated:
        intro += ('<div style="padding:0 0 10px;color:#8a0000">Updated — this '
                  'replaces the set sent earlier today.</div>')
    try:
        res = _mail.send_boards(
            subject=f"{header_title(today)} — {label}",
            to=to, title=TITLE_PREFIX.upper(), blocks=blocks, intro_html=intro,
            attach=True)
    except Exception as e:                            # noqa: BLE001
        return {"ok": False, "org": org,
                "channels": [{"channel": "email: " + ", ".join(to), "ok": False,
                              "error": f"{type(e).__name__}: {str(e)[:160]}"}]}
    ok = bool(res.get("ok"))
    if ok:
        # AFTER the send, never before: a recorded id whose mail then failed
        # would silently cost the owner that board for the rest of the day.
        _record_emailed(org, today, ids)
    return {"ok": ok, "org": org, "emailed": True,
            "channels": [{"channel": "email: " + ", ".join(to), "ok": ok,
                          "posted": ids if ok else [],
                          "present_ids": ids if ok else None,
                          "thread_ts": "", "error": "" if ok
                          else res.get("reason", "send failed")}]}


def _emailed_path():
    """Which boards this machine has already MAILED, per org per day.

    The channel path has had a "what's already posted today?" read since the
    beginning — `_post_to_channel` skips boards the thread already carries, and
    refuses to post at all when it cannot confirm. The EMAIL path had no
    equivalent, so every run mailed the whole set again.

    That is worse for an inbox than for a thread, and this module's own header
    says why: a thread is a container, eleven replies under one header still read
    as one thing, but "an inbox has no container, so eleven mails is eleven
    interruptions". On 2026-09-14 Joseph Logan got all 8 country trackers twice
    plus the Box follow-up twice — the Box catch-up run, whose whole job is to
    deliver the ONE board that lands late, re-sent all eight with it.
    """
    from pathlib import Path as _P
    p = (_P(__file__).resolve().parents[2] / "output" / "tableau_screenshots"
         / "_emailed.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _emailed_today(org: str, today: dt.date) -> set:
    """Board ids already mailed to this org today. Empty on any read problem —
    an unreadable state file must never STOP a send, only fail to dedupe one."""
    import json as _json
    try:
        data = _json.loads(_emailed_path().read_text(encoding="utf-8"))
        return set(data.get(f"{today.isoformat()}|{org}") or [])
    except Exception:                                 # noqa: BLE001
        return set()


def _record_emailed(org: str, today: dt.date, ids) -> None:
    """Add these ids to today's sent set. Best-effort, and it PRUNES old days so
    the file cannot grow forever."""
    import json as _json
    try:
        path = _emailed_path()
        try:
            data = _json.loads(path.read_text(encoding="utf-8"))
        except Exception:                             # noqa: BLE001
            data = {}
        keep_from = (today - dt.timedelta(days=7)).isoformat()
        data = {k: v for k, v in data.items()
                if str(k).split("|")[0] >= keep_from}
        key = f"{today.isoformat()}|{org}"
        data[key] = sorted(set(data.get(key) or []) | set(ids))
        path.write_text(_json.dumps(data, indent=1), encoding="utf-8")
    except Exception:                                 # noqa: BLE001
        pass


def _by_id_safe(page_id: str, pages: list) -> dict:
    from automations.tableau_screenshots import pages as _pm
    return _pm.by_id(page_id) or next(
        (p for p in pages if p.get("id") == page_id), {"id": page_id})


def run_lock(today: dt.date, note: str = ""):
    """The cross-machine claim on today's tracker posts. ONE per run: run.py
    holds it around its whole org loop, so each post_all inside nests
    re-entrantly (zero Sheets calls) instead of claiming + releasing per org —
    ~7 calls on the control workbook each, which under a 429 storm froze the
    10/28 Box catch-up past its 45m cap with nothing left to post. post_all
    still takes it itself so a direct caller is covered too."""
    from automations.shared.cross_machine_lock import SharedLock
    return SharedLock("tableau_screenshots|{}".format(today.isoformat()),
                      note=note)


def post_all(captures: list, pages: list, today: dt.date | None = None,
             *, dry_run: bool = False, replace: bool = False,
             org: str = DEFAULT_ORG, new_thread: bool = False,
             note: str = "", updated: bool = False) -> dict:
    """Post the thread + one image reply per captured tracker, to every channel
    this ORG posts into. `captures` is (spec, png_path) in post order; `pages` is
    the full ordered list used to build the header (so the header lists every
    tracker even if one failed to capture). replace=True re-posts today's thread:
    clear the old image replies, then post this set in order (for a same-day crop
    fix). An org in ORG_ORDER gets its own tracker order (header + replies).

    A LATE tracker (pages.py `late`) that this run isn't posting is annotated in
    the header as still coming. Note the header keeps its normal ORDER either way
    (Megan 2026-07-16) — Box stays where it belongs in the list even though its
    image lands last in the thread, because Slack only ever appends replies."""
    today = today or dt.date.today()
    channels = channels_for(org)
    from automations.tableau_screenshots import pages as _pages_mod

    # CROSS-MACHINE guard. _ChannelPostLock below is a flock, so it only sees
    # other runs on THIS machine — and "the mini is running the trackers while
    # the same report is kicked off from the laptop" is a normal day here. This
    # claims the report+day in the shared control workbook, which both machines
    # reach, so the second one waits instead of racing the dedup.
    #
    # Re-entrant per process and keyed on the report+day, NOT the org: a run that
    # posts 15 orgs claims once. Best-effort — if the sheet is unreachable we log
    # it and post anyway (see cross_machine_lock: duplicates are cosmetic, a
    # report that never goes out is not).
    _lock = run_lock(today, note="posting trackers ({})".format(org))

    # Filter + order to THIS org's tracker selection FIRST (a subset channel like
    # #domin8-b2b-sales, and the only route an opt_in_only board takes to a
    # channel). Drops both the header line (pages) and the image reply (captures)
    # for anything this org doesn't post, so nothing downstream re-introduces it.
    captures, pages, wanted = select_for_org(captures, pages, org)
    wanted_set = set(wanted)

    # Only the late trackers THIS org actually posts can be "still coming".
    late_all = [i for i in _pages_mod.late_ids() if i in wanted_set]
    pending_late = [i for i in late_all
                    if i not in {spec["id"] for spec, _ in captures}]

    if dry_run:
        return {
            "dry_run": True,
            "replace": replace,
            "new_thread": new_thread,
            "org": org,
            # An email org has no channels; naming the recipients here means a
            # preview always answers "where would this go?" the same way,
            # whichever kind of org it is.
            "channels": ([f"email: {a}" for a in emails_for(org)]
                         if is_email_org(org) else list(channels)),
            "pending_late": pending_late,
            "header": header_text(pages, today, pending_late, note, updated),
            "replies": [
                {"file": Path(p).name, "caption": reply_caption(spec, today),
                 "react": spec["react"]}
                for spec, p in captures
            ],
        }

    # NOTHING OWED -> clean no-op, never a failure (Megan 2026-07-24). This org's
    # selection excludes every board this run captured, so there is genuinely
    # nothing to post here. Deliberately generic — keyed off "captures is empty
    # after select_for_org", not off any org name — so ANY org that gains an
    # ORG_TRACKERS subset later gets the same clean no-op instead of a daily false
    # alarm. Today's case: the ~7am Box catch-up (--late-only) against
    # #domin8-b2b-sales, whose subset has no Box.
    #
    # Returning here also skips _post_to_channel, which would otherwise (a) call
    # ensure_thread with an EMPTY `pages`, creating a bare header-less thread in
    # the channel, and (b) fall through its "already has today's images" guard
    # (that guard requires a non-empty `captures`) to return
    # `all(...) if results else False` -> ok=False with no `error` key. That's the
    # phantom "post FAILED: see above" — see-above pointed at nothing because no
    # Slack call was ever made — which sank the whole Box run every morning.
    #
    # An org-wide empty capture can't reach this line: run.py exits 1 on
    # `if not captures` before post_all is called, so a real total-capture failure
    # is still a hard failure.
    if not captures:
        return {"ok": True, "skipped": True, "no_op": True, "org": org,
                "channels": [],
                "reason": "no board in this run belongs to this org's selection"}

    # ---- EMAIL ORG. No channel, no thread, no Slack client. One mail carrying
    # the same boards in the same order the thread would have had. It sits AFTER
    # the dry-run return and the nothing-owed no-op above so an email org gets
    # exactly the same previews and the same clean skips as a channel org —
    # the only thing that differs is the last step.
    if is_email_org(org):
        with _lock:
            return _email_all(captures, pages, today, org=org,
                              pending_late=pending_late, note=note,
                              updated=updated, resend=bool(replace or updated))

    client = smp._client()
    channel_results = []
    with _lock:
        for channel in channels:
            try:
                channel_results.append(
                    _post_to_channel(client, channel, captures, pages, today,
                                     replace=replace, late_all=late_all,
                                     new_thread=new_thread, note=note,
                                     updated=updated))
            except DedupReadUnavailable as e:
                # SOFT miss: we could not read what's already in this channel, so we
                # deliberately post NOTHING (a blind post duplicates today's thread).
                # `soft` tells run.py to record an INCOMPLETE + fire the alert without
                # exiting 1 — one unreadable channel must not fail the whole run.
                print(f"  {channel}: {e.method} failed ({e.err}) — SKIPPING this "
                      f"channel; can't confirm what's already posted, and posting "
                      f"blind would duplicate today's thread", flush=True)
                channel_results.append(
                    {"channel": channel, "ok": False, "soft": True,
                     "error": f"dedup read blocked: {e.method} → {e.err} "
                              f"(nothing posted — no duplicate thread)"})
            except Exception as e:
                # _slack_err already names the Slack code (or the exception type for a
                # non-Slack error) — no second type prefix.
                channel_results.append(
                    {"channel": channel, "ok": False, "error": _slack_err(e)[:160]})

    return {
        "ok": all(c.get("ok") for c in channel_results) if channel_results else False,
        "org": org,
        "channels": channel_results,
    }


def _org_has(client, org: str, owed: set, pages: list, today: dt.date) -> bool:
    """Every channel of this org carries every `owed` board, under a header that
    no longer says Tableau is behind (a full run is what clears that line)."""
    for ch in channels_for(org):
        ts, _legacy = find_thread_ts(client, ch, today)
        if not ts or not owed <= posted_ids(client, ch, ts, pages, today):
            return False
        head = _parent_text(client, ch, ts)          # "" = couldn't read it
        if not head or STALE_NOTICE in head:
            return False
    return True


def already_delivered(pages: list, selected_ids, orgs, today: dt.date, *,
                      org_token=None) -> bool:
    """True only when EVERY org already has every selected board it posts today.

    Read-only, and it never guesses: any channel it can't read, any board missing
    anywhere, any header still saying Tableau is behind -> False, and the run
    captures as before.

    `org_token(org)` is run._org_slack_token: a context that signs in as the
    workspace that owns the org's channel and yields "" when it can. Without it
    an org on another workspace answers False, which is why this never once said
    True from a full run until 2027-01-01: trang is one, and trang is in every
    full run. Lets the Box catch-up skip the browser entirely once a
    settle pass has already put Box everywhere (2026-10-28: it queued behind
    that pass for the shared tracker profile and was killed at 45m, raising a
    ❌ for a board every channel already had)."""
    try:
        from automations.office_metrics.offices import CROSS_WS_TOKEN_FILES
    except Exception:                                 # noqa: BLE001
        CROSS_WS_TOKEN_FILES = {}
    sel = set(selected_ids)
    try:
        home = smp._client()
        for org in orgs:
            owed = sel & set(tracker_ids_for(org, pages))
            if not owed:
                continue
            if is_email_org(org):
                if not owed <= _emailed_today(org, today):
                    return False
                continue
            if org not in CROSS_WS_TOKEN_FILES:
                if not _org_has(home, org, owed, pages, today):
                    return False
                continue
            if org_token is None:
                return False
            with org_token(org) as cannot:
                if cannot or not _org_has(smp._client(), org, owed, pages, today):
                    return False
        return True
    except BaseException:                             # noqa: BLE001 — incl. SystemExit
        return False
