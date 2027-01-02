"""THE office registry — the ONE place to add a single-office daily-metrics feed.

Each office is one row. Everything that differs between offices lives here and
nowhere else: the Slack channel, the owner name, the office's Sheet, its
ownerville name (for knocks), and its four ICD-scoped Tableau views. The generic
runner (runner.py) reads a row and runs the eight metrics against it, so there is
no per-office code to copy — a stale copy is exactly how the wrong channel gets
the wrong office's numbers.

ADD AN OFFICE
  1. In Tableau, clone these FOUR views, set the ICD/owner filter to the new
     office, and Save As a new name (keep the filter ON):
       - ongoing-cancel  (like RashadExpanded / AyaExpanded)
       - churn New Internet   (like INTRashad / INTAYA)
       - churn Wireless       (like WirelessRashad / WirelessAYA)
       - New Internet ABP     (like RashadNLABP / AyaINTABP)
  2. Add one Office(...) row below with those four view URLs, the office's
     Slack channel, owner name, Sheet id, and ownerville office name.
  3. `python -m automations.office_metrics.runner --office <key> --check`
     validates the whole table (see validate() — it REFUSES to run if any two
     offices share a channel or a view URL, which is the copy-paste mistake that
     would cross-post one office's numbers to another's channel).

The other four metrics (order_log, sales_6plus, cancels, disconnects) need NOTHING
per office but the owner name — they pull an org-wide view and filter to the owner
in Python. knocks needs the ownerville office name. So a new office is really just
"clone 4 views + fill one row."
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_T = "https://us-east-1.online.tableau.com/#/site/sci/views/"

# Shared ALL-OFFICE ABP view. The ABP module already FILTERS by owner, so every
# office pulls this ONE view (deduped across offices by the Step-2 crosstab cache)
# and slices to its own owner — no per-office ABP view needed.
# MUST be genuinely all-teams: AllOfficeINTABP was (PROVEN 2026-07-15, --prove-abp
# IDENTICAL for rashad 21 reps + aya 23 reps). Do NOT use RafLocalofficeINTABP
# (07afddc4) — despite the name/appearance it is scoped to RAF's office; the proof
# returned ZERO of Rashad's reps when sliced. The name of a view is not proof of
# its scope — always --prove-abp a candidate before pointing ABP at it.
#
# 2026-08-07: repointed to ALLEXP. The 'Metrics Call Last week data (Internet)'
# worksheet was rebuilt and now COLLAPSES to ICD-Owner level by default, so
# AllOfficeINTABP (and every non-expanded view) stopped emitting the 'Rep Name'
# column — ABP crashed for EVERY office. ALLEXP is Megan's all-owners, This-Week,
# rep-ROWS-EXPANDED saved view; it keeps Rep Name in the crosstab. Verified the
# same day it slices cleanly for all 10 ABP offices (raf/rashad/aya/cyrus/hammad/
# kash/salik/cody/haytham/trang), each with an office total + per-rep rows.
ALL_OFFICE_ABP_VIEW = (_T + "ATTTRACKER2_1-D2D/Metrics/"
                       "0d5c97aa-d39e-4541-bf88-a8e599ab5e69/ALLEXP?:iid=1")
# Flip to True only after the proof is clean for every office (sliced all-office
# == per-office view). When True, metrics_for() points ABP at the shared view.
# PROVEN + flipped 2026-07-15: --prove-abp IDENTICAL for rashad (21 reps) + aya
# (23 reps) — sliced all-office == per-office view, cell for cell.
ABP_USE_ALL_OFFICE = True

# Shared ALL-OFFICE churn views (verified all-office 2026-07-15: INTAllTeams = 88
# offices, WirelessAllTeams = 87, both contain Rashad + Aya). The churn parse,
# with env CHURN_SLICE_OWNER set, filters to the office's ICD owner and RECOMPUTES
# the office total from its reps (these views have no per-office Total row — churn
# counts sum cleanly, unlike the ongoing-cancel rate). Prove before flipping:
#   runner --office rashad --prove-churn
ALL_OFFICE_CHURN_NI = (_T + "ATTTRACKER2_1-D2D/CHURN/"
                       "907184c5-3782-4c32-92ff-919b63d5d402/INTAllTeams?:iid=1")
ALL_OFFICE_CHURN_WL = (_T + "ATTTRACKER2_1-D2D/CHURN/"
                       "66b10d0a-1bb2-441a-85b1-982977a9514e/WirelessAllTeams?:iid=1")
# Flip True only after --prove-churn is IDENTICAL for every office.
# PROVEN + flipped 2026-07-15: --prove-churn ALL IDENTICAL for rashad + aya
# (both NI + WL, 0 rep diffs, office totals match) — sliced all-office ==
# per-office view, cell for cell.
CHURN_USE_ALL_OFFICE = True

# Shared ALL-OFFICE ongoing-cancel view (AllExpanded, verified all-office). It has
# one combined Grand Total (no per-office subtotal) and the rate can't be
# averaged — but the crosstab carries summable count measures (Running Sum of
# Canceled Internet Orders / Internet Sales), so the slice recomputes each
# office's rate = sum(cancels)/sum(sales), the same trick as churn. Env
# ONGOING_CANCEL_SLICE_OWNER drives it. Prove: runner --office X --prove-cancel.
ALL_OFFICE_CANCEL_VIEW = (_T + "CancelRatesRunningSumRaf/InternetCancelRatesDoD/"
                          "878f4f05-e565-4e93-9c78-be4a8f96b73c/AllExpanded?:iid=1")
# TRUE (Megan 2026-07-15): EVERY office slices the one shared AllExpanded view —
# consistent (all offices computed identically, same window/colors) + fastest
# (one cached pull), same as churn/ABP. --prove-cancel confirmed the office TOTAL
# matches per-office cell-for-cell on shared days (rashad); the only per-office
# difference was that the OLD per-office views had a different date window, which
# standardising on AllExpanded removes. So no per-office cancel view is needed
# for anyone — a new office is pure config.
CANCEL_USE_ALL_OFFICE = True


@dataclass(frozen=True)
class Office:
    key: str            # CLI handle + shim identity, e.g. "rashad". unique.
    report_id: str      # manifest / Hub-card / orchestrator id (KEEP existing).
    label: str          # "Rashad's Local Office" — the ABP subtitle + logs.
    owner: str          # Sheet/owner name, e.g. "Rashad Reed".
    channel_id: str     # Slack channel to post into.
    channel_name: str   # "#elevate-sales" — display + the guard's messages.
    sheet_id: str       # this office's metrics workbook (churn + ABP fills).
    knocks_office: str  # ownerville office name for the knocks scrape.
    # Per-office view URLs — LEGACY. Every metric now slices a SHARED all-office
    # view (ABP/CHURN/CANCEL flags all True), so a new office leaves these EMPTY.
    # They stay only for rashad/aya history + as a fallback if a shared flag is
    # ever turned back off. validate() checks uniqueness of the non-empty ones.
    view_ongoing_cancel: str = ""
    view_churn_ni: str = ""
    view_churn_wl: str = ""
    view_abp: str = ""
    # Set ONLY when two offices share a channel (Salik + Hammad → #elite-prime-
    # sales): the owner name is added to the Metrics header so each gets its own
    # distinguishable thread. Empty = single-office channel, no label (default).
    header_label: str = ""
    # Onboarding extras (only ever set on offices added via office_onboarding —
    # the hardcoded rows above leave them default). website auto-brands Pay
    # Structure; business_name is the office's own brand for displays.
    website: str = ""
    business_name: str = ""
    # Per-office metrics-tab labels. Empty = the original D2D "Local Office - ..."
    # convention baked into the churn/ABP fills (so every existing office is
    # byte-identical). An office whose sheet uses the newer "Lucy ..." template
    # (onboarded offices) sets these to its own tab labels, so the fill writes to
    # the tab that actually exists. Passed to the fills as CHURN_NI_TAB /
    # CHURN_WL_TAB / ABP_TAB; an empty value there falls back to the default name.
    churn_ni_tab: str = ""
    churn_wl_tab: str = ""
    abp_tab: str = ""
    # Per-channel fan-out. Empty = the office posts ALL its metrics to the single
    # channel_id above (every existing office — byte-identical). When set, the
    # office posts each plan to its OWN channel with only that plan's metric slugs
    # (e.g. cancels-only to a leaders channel). Each element is a dict:
    #   {"channel_id","channel_name","slugs":[metric-slug,…],"header_label":""}
    # slugs are ReportKind.key values, which equal the runner's metric slugs.
    channel_plans: tuple = ()
    # IANA timezone of the office's own city — what "2pm local" means for that
    # office. NEVER set by hand on a row: filled from OFFICE_TIMEZONES below, which
    # is the one place to edit. See that dict for where the value comes from and
    # why ownerville can't be asked for it.
    timezone: str = ""
    # NDS owner: their metrics live in the NDS-SN (RES-ATT-OOF) workbook, not the
    # ATT-D2D one the standard boards pull. When True, the runner sources the NDS
    # equivalents (churn -> office_metrics.nds_churn, etc.). Default False = every
    # existing D2D office is byte-identical.
    nds: bool = False
    # Cross-workspace posting. Empty = post with the machine's default Lucy token
    # (the AO workspace — every existing office). Set to a filename under
    # ~/.config/recruiting-report/ holding a Slack BOT token (xoxb-…) when the
    # office's channel lives in a DIFFERENT Slack workspace than AO (e.g. trang's
    # #freshsuccess-all-leaders is in the FRESH SUCCESS workspace). The runner
    # loads it and posts THIS office's metrics with that token instead. See
    # [[project_trang_fresh_success]].
    slack_token_file: str = ""
    # EMAIL-ONLY OFFICES. Empty = this office posts to Slack, exactly as every
    # existing row does. Set to the owner's address(es) and the office has no
    # Slack channel at all: the runner captures the boards the metrics render and
    # mails them as ONE message from alphaletereporting@gmail.com instead
    # (office_metrics.email_digest). Joseph Logan / Logan Legacy Group is the
    # first — he has no Slack account, so "his channel" is an inbox (Megan
    # 2026-09-13).
    #
    # An email office leaves channel_id/channel_name EMPTY, and validate() knows
    # that: every other office must have a channel, this one must have addresses,
    # and neither may have both. One delivery per office, so there is never a
    # question of which one carried the day.
    email_to: tuple = ()
    # Owner who sells AT&T only some weeks (Salik — Eve 2026-12-09). True = a
    # week with no AT&T sales PAUSES the two metrics that need them (New
    # Internet ABP % + the Tableau Metrics shot): nothing posted, no alarm,
    # counted as OK. They come back on their own the first day a sale shows
    # in Tableau. False (every other office) = an owner missing from the view
    # still fails loudly, since that is also what a broken name looks like.
    pause_when_no_sales: bool = False

    @property
    def emails_only(self) -> bool:
        """True when this office's boards are DELIVERED BY EMAIL. Read this, not
        `channel_id == ""`, so the reason is visible at every call site."""
        return bool(self.email_to) and not (self.channel_id or "").strip()

    @property
    def views(self) -> dict:
        return {"ongoing_cancel": self.view_ongoing_cancel,
                "churn_ni": self.view_churn_ni,
                "churn_wl": self.view_churn_wl,
                "abp": self.view_abp}


# ---------------------------------------------------------------------------
# THE TABLE. One row per office. Add a row to add an office.
# ---------------------------------------------------------------------------
OFFICES: dict[str, Office] = {
    "rashad": Office(
        key="rashad",
        report_id="rashad_metrics",
        label="Rashad's Local Office",
        owner="Rashad Reed",
        channel_id="C0B3KTCCMT7",
        channel_name="#elevate-sales",
        sheet_id="11louWIU8IuSPrZLsMkRh8qEnO3wNqmeNwIOSKPpXzm8",
        knocks_office="Rashad Reed",
        view_ongoing_cancel=_T + "CancelRatesRunningSumRaf/InternetCancelRatesDoD/"
                            "b7cb521f-8535-4d3e-b4be-7a644065ad48/RashadExpanded?:iid=1",
        view_churn_ni=_T + "ATTTRACKER2_1-D2D/CHURN/"
                      "39c6f9f5-77c8-4de6-909e-5db242f9ee4a/INTRashad?:iid=1",
        view_churn_wl=_T + "ATTTRACKER2_1-D2D/CHURN/"
                      "2a80ee2a-7471-47ae-a592-27832a6e0ff5/WirelessRashad?:iid=1",
        view_abp=_T + "ATTTRACKER2_1-D2D/Metrics/"
                 "d932e0f6-72b4-4003-a5d1-4262137363de/RashadNLABP?:iid=1",
    ),
    "aya": Office(
        key="aya",
        report_id="aya_metrics",
        label="Aya's Local Office",
        owner="Aya Al-Khafaji",
        channel_id="C0AA85Y3FPE",
        channel_name="#indelible-sales",
        sheet_id="10t16jDAFDtQNytFWU6O6gJtoOFlg0UHLwoArTW_sRNg",
        knocks_office="Aya Al-Khafaji",
        view_ongoing_cancel=_T + "CancelRatesRunningSumRaf/InternetCancelRatesDoD/"
                            "64401f95-14e8-4b35-8c7c-7a61061cda1c/AyaExpanded?:iid=1",
        view_churn_ni=_T + "ATTTRACKER2_1-D2D/CHURN/"
                      "d3238662-2bb4-4e1f-86d0-487f13cc320b/INTAYA?:iid=1",
        view_churn_wl=_T + "ATTTRACKER2_1-D2D/CHURN/"
                      "43c24436-272f-444a-91b9-b7c467d19704/WirelessAYA?:iid=1",
        view_abp=_T + "ATTTRACKER2_1-D2D/Metrics/"
                 "c51fa7b7-f75d-4ca0-bb6a-f63c9a83eb32/AyaINTABP?:iid=1",
    ),
    # --- Offices added 2026-07-15 — PURE CONFIG (all metrics slice shared views,
    # no per-office Tableau views). owner = canonical name (alias sheet); the
    # churn/ABP/cancel slices match it case-insensitively. knocks_office = the
    # ownerville name (may differ from canonical — verified from OV).
    "cyrus": Office(
        key="cyrus", report_id="cyrus_metrics", label="Cyrus's Local Office",
        owner="Cyrus Wade", knocks_office="Cyrus Wade",
        channel_id="C0B1DHEFVLH", channel_name="#ambient-sales-1",
        sheet_id="1PVWJq4v1Ju3o5R3W3ugigxCaB1c3ZobRLsswx1tjdcc",
    ),
    "hammad": Office(
        key="hammad", report_id="hammad_metrics", label="Hammad's Local Office",
        owner="Hammad Haque", knocks_office="Muhammad UI Haque",
        channel_id="C06A6A8ED34", channel_name="#elite-prime-sales",
        sheet_id="1oJrhHAUA3k36VXiiN7yPGKYQmQ9gK7L4TSIYsklNoSA",
        header_label="Hammad Haque",       # shares #elite-prime-sales with Salik
    ),
    "kash": Office(
        key="kash", report_id="kash_metrics", label="Kash's Local Office",
        owner="Kash Rai", knocks_office="Akashdeep Rai",
        channel_id="C09AVM17PAR", channel_name="#palace-sales",
        sheet_id="1Nj7r35zyFNpupcN_2-KcEAI5JH8uPwqRnzJODDcWC5g",
    ),
    "salik": Office(
        key="salik", report_id="salik_metrics", label="Salik's Local Office",
        owner="Salik Mallick", knocks_office="Muhammad Waqar",
        channel_id="C06A6A8ED34", channel_name="#elite-prime-sales",
        sheet_id="1iJ4R99A6ul7jNYEEVEGlXT32pNf-He-oE0-N-EI_-78",
        header_label="Salik Mallick",      # shares #elite-prime-sales with Hammad
        pause_when_no_sales=True,          # sells AT&T some weeks (Eve 12/9)
    ),
    "cody": Office(
        key="cody", report_id="cody_metrics", label="Cody's Local Office",
        owner="Cody Cannon", knocks_office="Cody Cannon",
        channel_id="C0849EPM4LD", channel_name="#aeon-sales",
        sheet_id="1YMBUk-q4Jqx_TVFJB0vbtwK_7sIEDbEAMgsIZc-gmXc",
    ),
}

# ---------------------------------------------------------------------------
# Offices onboarded via the Metrics Onboarding tool (office_onboarding). They
# live in a COMMITTED sibling JSON that office_onboarding.apply regenerates from
# the 'Office Onboarding' tab, so a new D2D office is data — no row hand-added
# here, and the Hub card + Pay Structure (both read OFFICES) pick it up for free.
#
# STRICT NO-OP when the file is absent (today's state): the merge only runs if
# onboarded_offices.json exists and parses, and it never overrides a hardcoded
# row. A local file read at import mirrors branding.json — no network.
# ---------------------------------------------------------------------------
import json as _json                              # noqa: E402
from pathlib import Path as _Path                 # noqa: E402

_ONBOARDED_FILE = _Path(__file__).with_name("onboarded_offices.json")

# map an onboarded per_office_views {report_key: url} onto the Office view fields
_VIEW_FIELD = {"ongoing_cancel": "view_ongoing_cancel", "churn_ni": "view_churn_ni",
               "churn_wl": "view_churn_wl", "abp": "view_abp"}

# Per-office thresholds/notes captured at onboarding, keyed by office key. Not
# consumed by the runner yet (defaults hold); exposed for displays + later use.
ONBOARDED_EXTRA: dict = {}

# Committed per-office SECTION override — the runner posts ONLY these metric slugs
# for the listed office (values are ReportKind keys or runner slugs; both resolve
# through OWNER_KEY_TO_SLUG). This is the durable bridge for an office whose
# onboarding enrolled the all-11 D2D default but that only runs a subset — e.g.
# Isaiah/Legacy is WIRELESS-ONLY (Smart Circle retail, no new-internet/D2D), so
# every internet board posts blank and is dropped. `knocks_gaps` is intentionally
# omitted: his ownerville Disposition has no wireless campaign, so the Knocks/Gaps
# board renders empty (see knocks_pull) — it goes back in once that's sourced from
# the Time Tracker. TODO: retire this once onboarding writes the subset directly.
SECTION_OVERRIDES: dict = {
    # Isaiah / Legacy is WIRELESS-ONLY (Smart Circle retail, no new-internet/D2D).
    # Every office_metrics board is either N/A (the internet/D2D ones) or empty
    # (Wireless Churn has no data; the one Churn board bundles New-Internet +
    # Wireless so the internet half can't be dropped). An all-blank thread "looks
    # horrible" (Megan 2026-08-04), so this office posts NO metrics thread — its
    # reporting is its trackers (NDS + VZ+FTR SCI). Empty tuple = post nothing.
    # HELD: post NOTHING until the FULL wireless/NDS thread is ready (Megan
    # 2026-08-05: nothing posts until ALL his metrics are wired). Time Gaps
    # already works (sources from the Time Tracker), and the NDS-workbook boards
    # (order log / cancels / 6+ / disconnects / wireless churn / rep activations /
    # tableau — from NDS-SN RES-ATT-OOF) are the remaining build. When ALL are
    # ready, flip to ("knocks_gaps", <nds slugs...>). Empty tuple = post nothing.
    # HELD OFF (Megan 2026-08-05: nothing posts until ALL his metrics are ready).
    # Built + dry-run-verified so far: knocks_gaps (Time Gaps), churn (Wireless
    # Churn), rep_activations. Still BLOCKED on Raf's NDS views for order log /
    # wireless 6+ / wireless cancels. When ALL are wired + verified, flip to the
    # full slug list for go-live sign-off. Empty tuple = post nothing.
    # HELD OFF while mid-build. Built + verified: churn, rep_activations,
    # knocks_gaps (Time Gaps). ORDER LOG pull verified (166 rows) but its 3 renders
    # (order_log/cancels/sched_6plus) aren't built yet. Flip to the full slug list
    # only when every board renders + Megan signs off. Empty tuple = post nothing.
    # LIVE (Megan 2026-08-06 go-live). NDS thread, 6 boards: Time Gaps, Wireless
    # Churn, Rep Activations, Order Log, Canceled + Disconnected Orders. Header
    # lists exactly these; cancels/disconnects post "No new ... orders" on empty
    # days. Rep Activations + Order Log are SEPARATE boards (Megan 2026-08-07 —
    # both shown, not combined).
    "isaiah": ("knocks_gaps", "churn", "team_leaderboard", "rep_activations",
               "pending_orders", "activation_rate", "order_log", "cancels",
               "disconnects"),
    # drew (Precision, #precisionmanagement-nds-sales) is WIRELESS/NDS — owner
    # "DREW TEPPER[precision management team, inc.]" in the NDS-SN workbook (572
    # wireless orders, verified 2026-08-12). Wired like isaiah. Churn = per-rep,
    # sliced from the shared ChurnALlExp view. Time Gaps: his knocks_office
    # "Precision management Drew Tepper" isn't an ownerville name, so an alias maps
    # it to his office NUMBER 22583 (Megan 2026-08-12) — validated live at 4am (a
    # failed impersonation just omits the board, never posts blank).
    # BACK 2026-09-28 in #precision-management-att-sales (C0C4YKN7QGJ); the
    # same boards as isaiah/khalil MINUS Time Gaps -- he does not disposition
    # in OwnerVille, so there are no knocks to draw (Megan 2026-09-28).
    "drew": ("churn", "team_leaderboard", "rep_activations", "pending_orders",
             "activation_rate", "order_log", "cancels", "disconnects"),
}

# Onboarded office keys whose metrics come from the NDS-SN (RES-ATT-OOF) workbook
# (NDS owners), so the runner sources the NDS equivalents. Committed here (not in
# each mini's onboarded_offices.json) so it deploys via git like SECTION_OVERRIDES.
NDS_OFFICES: set = {"isaiah", "drew"}


# Offices whose Slack channel lives in a DIFFERENT workspace than AO, so their
# metrics must post with a workspace-specific BOT token instead of the machine's
# default AO 'Lucy' token. Maps office key -> token filename under
# ~/.config/recruiting-report/. Committed here (like NDS_OFFICES) so it survives
# an onboard_apply re-materialize (which regenerates onboarded_offices.json from
# the sheet and wouldn't otherwise carry this field). [[project_trang_fresh_success]]
CROSS_WS_TOKEN_FILES: dict = {"trang": "slack-token-freshsuccess"}

# EXTRA metrics channels an office posts into, ON TOP of whatever its onboarding
# record says. Office key -> [{"channel_id", "channel_name"}]. Committed here for
# the same reason CROSS_WS_TOKEN_FILES is: onboard_apply REGENERATES
# onboarded_offices.json from the onboarding sheet (apply._row), so a channel
# added after the office was onboarded would be wiped by the next --write.
#
# An extra channel gets the SAME sections as the office's primary thread — the
# ask is "post the metrics somewhere else too", not "post a different report".
#
# It is therefore a MIRROR, not a fan-out plan (Megan 2026-09-15). Fan-out runs
# every section once per channel: trang's first two days ran 18 metric
# subprocesses and pulled every Tableau view twice, ~7 minutes, for two threads
# of identical numbers. The runner now runs the office ONCE and re-uploads each
# finished board into the extra channel from the file it already rendered (see
# runner._mirror_env / slack_metrics_post.mirror_channels). A channel that wants
# a DIFFERENT set of sections is still a real fan-out — that is what the
# onboarding row's own `channel_plans` are for.
#
# trang (Megan 2026-09-14): Trang wants the daily metrics in #freshsuccess-team
# (C07QS80KJL8) as well as #freshsuccess-all-leaders. Same FRESH SUCCESS
# workspace, so the same FS bot token routes both; the bot is already a member.
# [[project_trang_fresh_success]]
#
# 2026-11-11: #freshsuccess-all-leaders was ARCHIVED, so #freshsuccess-team is
# now trang's PRIMARY (CHANNEL_OVERRIDES below) and the mirror is gone — a
# mirror into the primary itself would double-post.
EXTRA_CHANNEL_PLANS: dict = {}


# PRIMARY-channel moves for onboarded offices, applied on top of
# onboarded_offices.json. Committed here for the same reason as the tables
# above: onboard_apply regenerates that file from the sheet and would put the
# old channel back. Office key -> {"channel_id","channel_name","header_label"}.
#
# Two offices sharing one channel is the Salik + Hammad shape
# (#elite-prime-sales): each posts its OWN thread, told apart by header_label —
# validate() refuses the share unless BOTH offices carry one.
#
# isaiah + khalil (Francia 2026-10-02, Megan: "everforward should get both
# isaiah and khalil's metrics — like we do for salik and hammad"): Isaiah's
# thread moves from Legacy-Office-Sales (C06ACH05BC6) into #everforward-sales
# next to Khalil's.
CHANNEL_OVERRIDES: dict = {
    "isaiah": {"channel_id": "C0C2E04TY6N", "channel_name": "everforward-sales",
               "header_label": "Isaiah Revelle"},
    "khalil": {"channel_id": "C0C2E04TY6N", "channel_name": "everforward-sales",
               "header_label": "Khalil Mansour"},
    # trang (Megan 2026-11-11): #freshsuccess-all-leaders (C07TRPJ7HFH) was
    # archived in the FRESH SUCCESS workspace — "if the channel was archived we
    # no longer need to post in it". Everything goes to #freshsuccess-team.
    "trang": {"channel_id": "C07QS80KJL8", "channel_name": "#freshsuccess-team"},
}


def extra_channels(key: str) -> list:
    """The extra channels `key` mirrors its metrics thread into (ids + names)."""
    return [dict(x) for x in (EXTRA_CHANNEL_PLANS.get(key) or [])
            if (x.get("channel_id") or "").strip()]


def extra_channel_ids(key: str) -> list:
    return [x["channel_id"].strip() for x in extra_channels(key)]


def extra_channel_names(key: str) -> list:
    """Display names for the extra channels, falling back to the id."""
    return [(x.get("channel_name") or x["channel_id"]).strip()
            for x in extra_channels(key)]


# Each office's OWN timezone, keyed by office key. Committed here (like
# NDS_OFFICES / CROSS_WS_TOKEN_FILES) so it survives an onboard_apply
# re-materialize, which regenerates onboarded_offices.json from the sheet and
# would otherwise drop it.
#
# WHY THIS IS A TABLE AND NOT AN OWNERVILLE LOOKUP: ownerville has no per-office
# timezone. Its session blob carries `timezoneFullName`, but that describes the
# LOGGED-IN ACCOUNT, not the office being viewed — PROVEN 2026-08-25 by
# impersonating 21 different offices (our 11 plus a sample including the
# corporate parent account): every one returned "US/Central" while
# `officeOwnerName` stayed "Rafael Hidalgo" the whole time. A 50-office
# nationwide network is not 100% Central, and four of the offices below are not.
#
# WHERE THE VALUES COME FROM: ownerville Company Information (index.cfm?p=767)
# under impersonation DOES carry the office's own street address, and it changes
# per office. Harvested 2026-08-25 -> output/office_addresses.json (city/state/zip
# per office, kept as the provenance record). The city determines the zone:
#   Lubbock / Tyler / Fort Worth / Corpus Christi / Austin / San Antonio /
#   Dallas TX -> America/Chicago   (no office is in the El Paso Mountain sliver)
#   Indianapolis IN -> America/Indiana/Indianapolis (Eastern, observes DST)
#   Southfield MI   -> America/Detroit      (Eastern)
#   Wilkes-Barre PA -> America/New_York     (Eastern)
# An office that MOVES needs this re-harvested — re-run
# output/_harvest_office_addresses.py.
OFFICE_TIMEZONES: dict = {
    "rashad":  "America/Chicago",              # Lubbock, TX
    "aya":     "America/Indiana/Indianapolis",  # Indianapolis, IN — EASTERN
    "cyrus":   "America/Chicago",              # Tyler, TX
    "hammad":  "America/Detroit",              # Southfield, MI — EASTERN
    "kash":    "America/Chicago",              # Fort Worth, TX
    "salik":   "America/Detroit",              # Southfield, MI — EASTERN
    "cody":    "America/Chicago",              # Corpus Christi, TX
    "haytham": "America/Chicago",              # Austin, TX
    "jose":    "America/Los_Angeles",          # Legacy Shore Marketing, California (Megan 2026-10-28; ECO sign-up tz Pacific)
    "aiden":   "America/Los_Angeles",          # Atoori Management, north LA county (Tableau zips, 2026-11-03) -- PACIFIC
    "george-delgado": "America/New_York",     # Skyline Elite (NDS), Miami FL (Colten 2026-11-12) -- EASTERN
    "nigel":   "America/Los_Angeles",          # VP Executives, Portland OR (order-log zips 97211-97232, 2026-11-06) -- PACIFIC
    "oren":    "America/Chicago",               # Omnia Management, Kansas City metro (order-log zips 66062/66212/641xx, 2026-11-06) -- CENTRAL
    "miguel":  "America/Los_Angeles",          # Nobilis Marketing Group (ATT Fiber, 24145), Sacramento CA (order-log zips 958xx, 2026-11-06) -- PACIFIC
    "emiliano": "America/Los_Angeles",         # Vincere Marketing (ATT Fiber, 22001), Gold River / Sacramento CA (captainship zones.py) -- PACIFIC
    "natalia": "America/Los_Angeles",          # Zora Industries (ATT Fiber, 23431), San Leandro CA (captainship zones.py) -- PACIFIC (OwnerVille address, harvested)
    "hasan":   "America/Chicago",              # Ascend Elite Marketing (ATT Fiber, 24337), Waco TX (captainship zones.py) -- CENTRAL. Not hasani (Covenant).
    "vincent": "America/Chicago",              # Vincent Dodson / Relevant Specialized Connections (ATT Fiber, 24332), Lubbock TX -- CENTRAL. Metrics only, not on Lucy ECO.
    "dana":    "America/Chicago",              # Third Coast Events (NDS), Houston TX (OwnerVille office address, harvested 2026-12-10) -- CENTRAL
    "alex":    "America/Los_Angeles",          # Ascend Marketing Group (NDS), Alex Haberlach: Westminster CA per Tableau (11/29 pull) + his Slack clock -- PACIFIC
    "alex-roberts": "America/Los_Angeles",    # Alex Roberts (ATT Fiber, 17274), Portland OR (captainship zones.py) -- PACIFIC. Not alex (Haberlach).
    "algemar": "America/Denver",       # Se7en Summit Acquisitions (ATT Fiber, AppStream 24362), Algemar Kennel: El Paso TX -- MOUNTAIN (his Slack profile says Central; the office is in El Paso)
    "jean": "America/Chicago",          # Jean Bueno / Good Strategies, Inc. (ATT Fiber assumed, AppStream 24459), Kansas City MO (OwnerVille office address, read 2027-01-01) -- CENTRAL
    "zaid":   "America/New_York",              # Zaid Arabiyat / Aces Acquisitions (NDS, Khalil's captainship): Boston MA + southern NH by order-log zips (02124, 03103, 03060, 01841) and his Slack clock -- EASTERN
    "juan":   "America/Chicago",               # Juan Lucio / Lucio Marketing (NDS), Corpus Christi TX (order-log zips 784xx; OV address McAllen) -- CENTRAL
    "sahil":   "America/New_York",             # M Coast, Raleigh NC -- Eastern
    "starr":   "America/Los_Angeles",          # Nova Management, Fremont CA -- Pacific
    "atef":    "America/Denver",               # Domin8 Acquisitions, Denver CO — Mountain
    "trang":   "America/Chicago",              # San Antonio, TX
    "isaiah":  "America/Chicago",              # Dallas, TX
    "nii":     "America/New_York",             # Wilkes-Barre, PA — EASTERN
    "colten":  "America/New_York",             # Hollywood, FL — EASTERN (ECO sign-up)
    "drew":    "America/New_York",             # Maitland (Orlando), FL — EASTERN
    "maxamad": "America/Chicago",              # Central (ECO sign-up + Slack profile)
    "jenny":   "America/New_York",             # Figspire Management — EASTERN (Slack profile, 2026-10-06)
    "tre":     "America/Chicago",              # Mission III Management, Houston — CENTRAL (Slack profile, 2026-10-07)
    "luke":    "America/Los_Angeles",          # Takeoff Enterprises — PACIFIC (Slack profile, 2026-10-06)
    "valeria": "America/New_York",             # Altura Marketing, Tampa FL — EASTERN (company site, 2026-10-08)
    "jairo":   "America/New_York",             # Miami, FL — EASTERN (ECO sign-up, 305 number)
    "frank":   "America/New_York",             # Peak Management, South Shore org (FL) — EASTERN; confirm on his ECO sign-up
    "hasani":  "America/Chicago",              # Covenant United, Austin TX — CENTRAL (OwnerVille address, harvested 2026-10-20)
    "steve":   "America/Chicago",              # Luxe Global Consulting, Abilene TX — CENTRAL (OwnerVille address, harvested 2026-10-20)
    "omar":    "America/Detroit",              # Kalkan Marketing, Dearborn MI — EASTERN (ad photo threads config, 2026-10-19)
    "samuel":  "America/New_York",             # Dynasty Growth Group, South Shore org — EASTERN (ECO sign-up 2026-10-21)
    "lajahnik": "America/Denver",              # Aventis Consulting, Utah — MOUNTAIN (customer 801/385 numbers on her order log, 2026-10-09)
    "joseph":  "America/Detroit",              # Logan Legacy Group, Grandville, MI — EASTERN
}

# The fallback for an office nobody has harvested yet. Most of the org is Texas,
# so Central is the right guess — but a GUESS is not a fact: `unconfirmed_timezones()`
# lists every office running on it, and any schedule that fires on office-local
# time must say so out loud rather than silently assuming.
DEFAULT_TIMEZONE = "America/Chicago"


# WHICH LUCY RUNS A D2D OFFICE'S DAILY METRICS, by the office's time zone
# (lucy-cleanup 2.2 + 6.2, Megan 2026-12-01: "divvy them up ... 100% lean").
# Only boxes on Raf's OwnerVille login qualify (Tableau signs in through it,
# and knocks read it): Lucy 1, 3, 4. Lucy 2 is Carlos's. Lucy 1 is the box
# being lightened. office_onboarding.apply reads this so a NEW office lands on
# a real box instead of defaulting to Lucy 1. West moves to Lucy 3 together
# with the existing West offices (card step 2.7,
# output/lucy-cleanup/apply_metrics_split.py), not before.
METRICS_BOX_BY_ZONE = {"eastern": "Lucy 4", "central": "Lucy 4", "west": "Lucy 4"}
# NDS offices stay on Lucy 4 whatever their zone. Lucy 3's dry run on 12/01
# read 0 of Jose's NDS orders where Lucy 4 read 154, and the NDS churn view
# never loaded there (twice). Until that's explained (card step 2.6.5), an NDS
# office on Lucy 3 would post wrong numbers with no error.
METRICS_BOX_NDS = "Lucy 4"
_EASTERN_PREFIXES = ("America/New_York", "America/Detroit", "America/Indiana/",
                     "America/Kentucky/")
_WEST_PREFIXES = ("America/Denver", "America/Phoenix", "America/Boise",
                  "America/Los_Angeles")


def zone_group(timezone: str) -> str:
    """'eastern', 'central' or 'west' for an IANA zone (unknown -> central)."""
    tz = (timezone or "").strip()
    if tz.startswith(_EASTERN_PREFIXES):
        return "eastern"
    if tz.startswith(_WEST_PREFIXES):
        return "west"
    return "central"


def metrics_box_for(timezone: str, nds: bool = False) -> str:
    """The Lucy that runs a D2D office's daily metrics for this time zone."""
    if nds:
        return METRICS_BOX_NDS
    return METRICS_BOX_BY_ZONE[zone_group(timezone)]



def _merge_onboarded() -> None:
    if not _ONBOARDED_FILE.exists():
        return
    try:
        rows = _json.loads(_ONBOARDED_FILE.read_text())
    except Exception:
        return
    for r in rows:
        key = (r.get("key") or "").strip()
        # only D2D rows belong here; never clobber a hardcoded office
        if not key or key in OFFICES or r.get("machine", "Lucy 1") == "__b2b__":
            continue
        # Display label: capitalize the leading word so an onboarding record that
        # stored a lowercase name ("trang's Local Office") still shows title-cased
        # ("Trang's Local Office") wherever o.label surfaces (e.g. the ABP
        # subtitle). Only the DISPLAY string — o.owner stays exactly as stored
        # because it's the Tableau/ownerville match key. [[feedback_always_titlecase_names]]
        _label = r.get("label") or f"{key.title()}'s Local Office"
        if _label:
            _label = _label[:1].upper() + _label[1:]
        kw = dict(
            key=key, report_id=r.get("report_id") or f"{key}_metrics",
            label=_label,
            owner=r.get("owner", ""), channel_id=r.get("channel_id", ""),
            channel_name=r.get("channel_name", ""), sheet_id=r.get("sheet_id", ""),
            knocks_office=r.get("knocks_office", "") or r.get("owner", ""),
            header_label=r.get("header_label", ""),
            website=r.get("website", ""), business_name=r.get("business_name", ""),
            churn_ni_tab=r.get("churn_ni_tab", ""),
            churn_wl_tab=r.get("churn_wl_tab", ""),
            abp_tab=r.get("abp_tab", ""),
            slack_token_file=CROSS_WS_TOKEN_FILES.get(
                key, r.get("slack_token_file", "")),
            # Owner has no Slack: deliver by email. Tuple because Office is
            # frozen, and a list would make the row unhashable.
            email_to=tuple(a.strip() for a in (r.get("email_to") or [])
                           if (a or "").strip()),
            # NDS either by the committed set (isaiah/drew, pre-campaign) or by
            # the office's own campaign from the onboarding form.
            nds=(key in NDS_OFFICES or r.get("campaign") == "nds_d2d"))
        # A campaign-onboarded NDS office runs the same section subset drew
        # does — derived from what they actually enrolled, so the runner never
        # fires fiber-only boards at a wireless office. Owner-facing report
        # keys -> runner slugs (the NDS flavor of OWNER_KEY_TO_SLUG).
        if r.get("campaign") == "nds_d2d" and key not in SECTION_OVERRIDES:
            _NDS_KEY_TO_SLUG = {"knocks": "knocks_gaps", "order_log": "order_log",
                                "cancels": "cancels", "disconnects": "disconnects",
                                "churn_wl": "churn", "activations": "rep_activations"}
            _slugs = tuple(_NDS_KEY_TO_SLUG[k]
                           for k in (r.get("enrolled_reports") or [])
                           if k in _NDS_KEY_TO_SLUG)
            # Activation Rate by Rep rides with Rep Activations: no form
            # checkbox exists for it, and every NDS thread gets it (Megan
            # 2026-10-05: "add it to all NDS threads").
            # Pending Orders rides with it too, right after Rep Activations
            # (Colten 2026-10-26, Megan: "everyone in NDS").
            if "rep_activations" in _slugs:
                i = _slugs.index("rep_activations") + 1
                _slugs = (_slugs[:i] + ("pending_orders", "activation_rate")
                          + _slugs[i:])
                # 🏆 Team Leaderboard rides with it too (Khalil 2026-12-17,
                # a photo of his page in Carlos's NDS Metrics thread: "Where
                # I can get it in my metrics?"; Megan the same day: "add for
                # all nds offices").
                _slugs = _slugs + ("team_leaderboard",)
            if _slugs:
                SECTION_OVERRIDES[key] = _slugs
        for rk, url in (r.get("per_office_views") or {}).items():
            fld = _VIEW_FIELD.get(rk)
            if fld and url:
                kw[fld] = url
        _move = CHANNEL_OVERRIDES.get(key)
        if _move:
            kw.update({f: _move[f] for f in
                       ("channel_id", "channel_name", "header_label") if _move.get(f)})
        # Per-channel fan-out: build channel_plans ONLY when there are 2+ plans AND
        # every one has a resolved channel_id (Megan sets these on finalize). If any
        # id is missing, fan-out stays OFF and the office posts everything to its
        # primary channel — a safe fallback, never a crash or a lost metric.
        _plans, _ok = [], True
        for p in (r.get("channel_plans") or []):
            cid = (p.get("channel_id") or "").strip()
            if not cid:
                _ok = False
                break
            _plans.append({"channel_id": cid,
                           "channel_name": p.get("channel_name", ""),
                           "slugs": p.get("report_keys") or p.get("slugs") or [],
                           "header_label": p.get("header_label", "")})
        # NOTE: EXTRA_CHANNEL_PLANS deliberately does NOT join this list. Those
        # channels get a mirrored copy of the one run (see the table above), so
        # adding one here would restore the double pull it exists to remove.
        if _ok and len(_plans) > 1:
            kw["channel_plans"] = tuple(_plans)
        try:
            OFFICES[key] = Office(**kw)
            ONBOARDED_EXTRA[key] = {"thresholds": r.get("thresholds", {}),
                                    "notes": r.get("notes", ""),
                                    "enrolled_reports": r.get("enrolled_reports", [])}
        except Exception:
            # a malformed row must never break import for the live offices
            continue


def _apply_timezones() -> None:
    """Stamp OFFICE_TIMEZONES onto every row — hardcoded and onboarded alike —
    so consumers read `office.timezone` and never the dict."""
    import dataclasses as _dc
    for key, off in list(OFFICES.items()):
        if not off.timezone:
            OFFICES[key] = _dc.replace(
                off, timezone=OFFICE_TIMEZONES.get(key, DEFAULT_TIMEZONE))


def unconfirmed_timezones() -> list:
    """Office keys running on DEFAULT_TIMEZONE because nobody harvested theirs.
    A caller that schedules on office-local time should print this, not hide it."""
    return sorted(k for k in OFFICES if k not in OFFICE_TIMEZONES)


_merge_onboarded()
_apply_timezones()

ORDER = list(OFFICES)          # stable order for listing


def get(key: str) -> Office:
    try:
        return OFFICES[key]
    except KeyError:
        raise SystemExit(f"unknown office {key!r}. known: {', '.join(ORDER)}")


class ConfigError(Exception):
    """The office table is internally inconsistent — refuse to run."""


def validate() -> list[str]:
    """Hard structural check of the whole table. Returns [] when clean, else a
    list of problems. This is the anti-'wrong channel gets wrong info' guard:
    the ONLY way an office posts another office's numbers is if its config points
    at another office's channel or view, i.e. a duplicated value from copying a
    row and forgetting to swap it. So every channel and every view URL must be
    UNIQUE across the table, every field present, every view a real Tableau URL.
    The runner calls this at startup and aborts before any pull or post."""
    problems: list[str] = []
    # An EMAIL-ONLY office has no channel by design, so the channel fields are
    # required of everyone else and its addresses are required of it. The same
    # anti-crosspost logic either way: the one thing that must never happen is an
    # office whose destination is blank or is somebody else's.
    required = ("report_id", "label", "owner", "sheet_id", "knocks_office")
    required_slack = ("channel_id", "channel_name")

    seen_channel: dict[str, str] = {}
    seen_email: dict[str, str] = {}
    seen_view: dict[str, str] = {}
    seen_report: dict[str, str] = {}
    for key, o in OFFICES.items():
        if o.key != key:
            problems.append(f"{key}: row key {o.key!r} != dict key {key!r}")
        for f in required:
            if not (getattr(o, f) or "").strip():
                problems.append(f"{key}: empty {f}")
        if o.email_to and (o.channel_id or "").strip():
            problems.append(
                f"{key}: has BOTH a Slack channel ({o.channel_name}) and "
                f"email_to ({', '.join(o.email_to)}) — pick one. Two "
                f"destinations means two half-answers to 'did today go out?'")
        elif o.email_to:
            for addr in o.email_to:
                if "@" not in addr:
                    problems.append(f"{key}: email_to {addr!r} is not an address")
                # Two offices mailing the SAME person is the email flavour of the
                # shared-channel mistake: one inbox, two 'Daily Metrics' mails,
                # no way to tell whose numbers are whose.
                elif addr.lower() in seen_email:
                    problems.append(
                        f"{key}: {addr} already receives {seen_email[addr.lower()]!r}"
                        f" — one office per recipient, or the two days of numbers "
                        f"arrive indistinguishable")
                else:
                    seen_email[addr.lower()] = key
        else:
            for f in required_slack:
                if not (getattr(o, f) or "").strip():
                    problems.append(f"{key}: empty {f}")
        # channel sharing — two offices MAY share a channel, but ONLY if BOTH set
        # a header_label so they post to distinct, distinguishable threads
        # (Salik + Hammad → #elite-prime-sales). Without labels their numbers
        # would merge into one thread. An email office has no channel_id; the
        # guard must not read every one of them as "sharing the empty channel".
        if o.emails_only:
            pass
        elif o.channel_id in seen_channel:
            other_key, other_labeled = seen_channel[o.channel_id]
            if not (o.header_label and other_labeled):
                problems.append(
                    f"{key}: channel {o.channel_id} ({o.channel_name}) already "
                    f"used by {other_key!r} — two offices sharing a channel BOTH "
                    f"need a header_label (distinct threads)")
        else:
            seen_channel[o.channel_id] = (key, bool(o.header_label))
        # report_id uniqueness — shared id => clobbered manifest / wrong pill.
        if o.report_id in seen_report:
            problems.append(f"{key}: report_id {o.report_id!r} already used by "
                            f"{seen_report[o.report_id]!r}")
        else:
            seen_report[o.report_id] = key
        # view uniqueness — only for POPULATED legacy views (rashad/aya). A new
        # office slices the shared views and leaves these empty, so skip empties.
        for vname, url in o.views.items():
            if not (url or "").strip():
                continue
            if not re.match(r"^https://[\w.-]+/#/site/sci/views/\S+", url):
                problems.append(f"{key}: {vname} is not a sci Tableau view URL: "
                                f"{url!r}")
            if url in seen_view:
                problems.append(
                    f"{key}: {vname} view URL is IDENTICAL to "
                    f"{seen_view[url]!r} — clone the view + change the ICD "
                    f"filter; a shared view posts the wrong office's numbers")
            else:
                seen_view[url] = f"{key}.{vname}"
    return problems


def assert_valid() -> None:
    problems = validate()
    if problems:
        raise ConfigError(
            "office table is inconsistent — refusing to run:\n  - "
            + "\n  - ".join(problems))
