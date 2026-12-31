"""Generic single-office daily-metrics runner.

  python -m automations.office_metrics.runner --office rashad            # plan
  python -m automations.office_metrics.runner --office rashad --dry-run  # pull, no post
  python -m automations.office_metrics.runner --office rashad --live     # post as Lucy
  python -m automations.office_metrics.runner --office rashad --only churn
  python -m automations.office_metrics.runner --office aya --check       # validate table

One office's config lives in offices.py; this file is the same for every office.
It replaces the hand-copied rashad_metrics/aya_metrics runners (which now shim in
here) so the eight-metric logic can't drift between offices. The eight metrics:
FOUR pull an org-wide view and filter to --owner (order_log, sales_6plus, cancels,
disconnects — need only the owner name), THREE pull the office's own ICD-scoped
Tableau views (ongoing_cancel, churn, abp), ONE scrapes ownerville (knocks).

Continue-on-failure: any metric that crashes/times-out is skipped, the rest run;
a partial run exits 0 (so the orchestrator doesn't retry the whole --live run and
double-post) but records the misses in the manifest, which flips the Hub pill to
orange and scopes an --only retry.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from automations.office_metrics import offices as _off
from automations.office_metrics.offices import Office

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

REPO_ROOT = Path(__file__).resolve().parents[2]
PER_METRIC_TIMEOUT_S = 20 * 60
# A too-big Order Log posts one file per rep, same allowance Raf's has.
ORDER_LOG_TIMEOUT_S = 35 * 60

# Per-office ✅/❌ results for TODAY, read by the ONE Hub card's checklist
# (dashboard._channel_status). Mirrors the Tableau trackers' _posted_today.json:
# one card covering many destinations is only safe if the card shows which
# office missed — a single red light would hide a lone office failing.
OFFICE_STATUS_FILE = REPO_ROOT / "output" / "office_metrics" / "_posted_today.json"

# The main #alphalete-sales report is the SAME 11 metrics for Raf's LOCAL
# OFFICE, but it predates this runner and still lives in its own module with its
# own CLI (live by default, --only takes a comma list). Megan 2026-07-16 wants it
# on the ONE shared card as the first office, so --all runs it too and it gets a
# checklist row. Its internals are NOT migrated into offices.py: its knocks
# module doesn't impersonate an office and its views differ, so folding it in
# properly is a separate proof-gated job — not worth risking the main report to
# save a button.
MAIN_OFFICE_LABEL = "Raf's Local Office"
MAIN_OFFICE_CHANNEL = "#alphalete-sales"
MAIN_OFFICE_MODULE = "automations.daily_metrics.run"


def status_label(label: str, channel_name: str) -> str:
    """The one true checklist-row key for an office (also used by the main
    report's module, so its row lands in the same place)."""
    return f"{label} — {channel_name}"


def _status_order() -> dict:
    """Checklist order: the main office first, then the registry's order — so
    the card reads as a stable roster, not finish order."""
    order = {status_label(MAIN_OFFICE_LABEL, MAIN_OFFICE_CHANNEL): 0}
    for i, k in enumerate(_off.ORDER):
        o = _off.OFFICES[k]
        # Same label the writer uses — a fan-out office's row key carries its
        # full channel list, and the two must agree or ordering breaks.
        order[status_label(o.label, _office_channels_label(o))] = i + 1
    return order


def record_status(label: str, channel_name: str, *, ok: bool,
                  error: str = "") -> None:
    """Record ONE office's outcome in the shared per-office status file.

    Read-modify-write keyed by the office's label, so each office's run (4am
    orchestrator OR a manual card button) updates only its own row and the card
    shows the whole roster. Resets when the file is from an earlier day, so a
    stale checklist can never read as today's. Best-effort — a status-file
    hiccup must never fail an otherwise-good run."""
    try:
        OFFICE_STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
        today = dt.date.today().isoformat()
        data = {}
        if OFFICE_STATUS_FILE.exists():
            try:
                data = json.loads(OFFICE_STATUS_FILE.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                data = {}
        if data.get("date") != today:
            data = {"date": today, "channels": []}
        key = status_label(label, channel_name)
        rows = [r for r in (data.get("channels") or []) if r.get("label") != key]
        rows.append({"label": key, "ok": bool(ok), "error": (error or "")[:200]})
        order = _status_order()
        rows.sort(key=lambda r: order.get(r.get("label", ""), 99))
        data["channels"] = rows
        OFFICE_STATUS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001 — never fail the run over the checklist
        pass


def dest_name_email(o) -> str:
    """How an email office is NAMED in the run summary. A channel name is where
    the boards went; for this office that is a list of addresses."""
    return "email: " + ", ".join(getattr(o, "email_to", ()) or ())


def _office_channels_label(o: Office) -> str:
    """Every channel this office posts into, for its Hub checklist row — a
    fan-out office reads 'Office — #main + #leaders', not just the primary
    (Megan 2026-08-20: the card must list the added channels).

    An email-only office has no channel; the Hub row names the inbox instead, so
    the card says where the day actually went rather than showing a blank."""
    if getattr(o, "emails_only", False):
        return dest_name_email(o)
    plans = getattr(o, "channel_plans", ()) or ()
    names = [(p.get("channel_name") or p.get("channel_id") or "").strip()
             for p in plans]
    names = [n for n in names if n]
    if not names:
        names = [o.channel_name]
    # A mirrored extra channel is a destination like any other as far as the card
    # is concerned — the day lands there too, so the row has to say so even
    # though the run pulled once.
    for extra in _off.extra_channel_names(o.key):
        if extra and extra not in names:
            names.append(extra)
    if len(names) > 1:
        return " + ".join(names)
    return o.channel_name


def _record_office_status(o: Office, *, ok: bool, error: str = "") -> None:
    """record_status for a registry Office."""
    record_status(o.label, _office_channels_label(o), ok=ok, error=error)


# Harvest-once CANARY for the Order Log ALLREPS pull — office keys whose order_log
# metric reads the primed cache instead of scraping. The ALLREPS "A.Order Log"
# crosstab is byte-identical across all 8 offices (proof_order_log VERDICT
# IDENTICAL, 2026-07-29) and harvest_prime warms it before these run, so serving
# it from cache is safe. Rolling out ONE office first (mirrors the churn canary
# that flipped daily_metrics only): this set reads cache; the other 7 stay live
# until a morning is watched. Widen by adding keys; EMPTY set = full rollback to
# live. Fail-safe regardless: a cache miss / stale / any error → live scrape.
_HARVEST_ORDER_LOG_OFFICES = {"rashad"}


# NDS offices with no captainship (not in Dylan's NDSActivationbyRep view):
# their Activation Rate board stays on the order-log version.
_ACT_RATE_ORDER_LOG_OFFICES = {"aiden"}

# Fiber offices that get the per-rep Activation Rate board (fiber_activation_rate).
# None = EVERY Fiber office (Eve 2026-11-12, after a day on Haytham only); a set
# of office keys narrows it again.
_FIBER_ACT_RATE_OFFICES = None


def _gets_fiber_act_rate(o: Office) -> bool:
    return not o.nds and (_FIBER_ACT_RATE_OFFICES is None
                          or o.key in _FIBER_ACT_RATE_OFFICES)


# The two boards of the "Daily Knocks + Weekly Knocks" thread (Raf 2026-12-13).
# They travel as a pair and never appear on the Metrics header.
KNOCKS_SLUGS = ("knocks_gaps", "knocks_week")


def _knocks_week(o: Office) -> dict:
    """📋 the week so far, right after the daily board whose day it adds."""
    return dict(slug="knocks_week", label="📋 Weekly Knocks (week so far)",
                module="automations.knocks_running_week.run", owner_args=[],
                env={"KNOCKS_OFFICE": o.knocks_office},
                # Exits non-zero only when nothing was posted — safe to retry.
                retry_on_fail=1, dry_flag="--dry-run", post_flag="--live")


def _pair_knocks(metrics: list, full: list) -> list:
    """The weekly board goes exactly where the daily one goes, whatever picked
    the office's sections (override, enrollment, Thread Builder plan)."""
    week = next((m for m in full if m["slug"] == "knocks_week"), None)
    out = []
    for m in metrics:
        if m["slug"] == "knocks_week":
            continue
        out.append(m)
        if m["slug"] == "knocks_gaps" and week:
            out.append(week)
    return out


def _nds_metrics(o: Office) -> list[dict]:
    """Boards for an NDS owner — sourced from the NDS-SN (RES-ATT-OOF) workbook,
    NOT the ATT-D2D one the standard boards pull (an NDS owner isn't in that book,
    so those come back blank). Built incrementally; a board not yet wired is simply
    absent from the thread. Same dict shape as metrics_for so build_destinations /
    _run_one treat them identically. SECTION_OVERRIDES still gates which post."""
    return [
        # 🚪 TeleMapper Knocks — an NDS owner has no Disposition page (their
        # reps don't disposition; they clock in and knock), so knocks_run
        # fills the Total Knocks slot with the TELEMAPPER KNOCKS board (the
        # ownerville Time Tracker table: first/last knock, breaks, gaps,
        # sales time, sales — Raf's reference screen, 2026-08-22).
        # ONE post, like fiber: that board already carries Gaps + Total Gaps,
        # so the separate Time Gaps image was the same data twice (Megan
        # 2026-08-25, "should have been universal"). Label says so, because
        # the thread header is a promise about what's coming.
        dict(slug="knocks_gaps", label="🚪 TeleMapper Knocks (with Time Gaps)",
             module="automations.rashad_metrics.knocks_run", owner_args=[],
             # KNOCKS_EXTRA_TOTALS="" — an NDS board has no fiber columns, so
             # Chan's fiber totals line (Raf 2026-08-23) is fiber-only.
             # KNOCKS_OFFICE_KEY rides alongside KNOCKS_OFFICE so knocks_run
             # can ask the relay for this office's OWN relayed board before it
             # scrapes. Both halves come from this one registry row, which is
             # what lets knocks_relay assert the join instead of guessing it:
             # the relay keys by office key ('kash') and the scrape by the
             # ownerville name ('Akashdeep Rai'), and four of the thirteen
             # metrics offices differ that way. SET IN BOTH SECTION
             # DEFINITIONS -- an NDS office reaching the same knocks_run
             # through a different dict is exactly how a fix lands in one
             # place and not its sibling.
             env={"KNOCKS_OFFICE": o.knocks_office,
                  "KNOCKS_OFFICE_KEY": o.key,
                  "KNOCKS_EXTRA_TOTALS": ""},
             retry_on_fail=1, dry_flag="--dry-run", post_flag="--live"),
        _knocks_week(o),
        # 📊 Wireless Churn — per-rep, day-over-day. nds_churn slices the shared
        # ChurnALlExp view to this owner + fills THIS office's own churn tab, so
        # CHURN_SHEET_ID must be the office's sheet (else it defaults to Isaiah's).
        dict(slug="churn", label="📊 Wireless Churn",
             module="automations.office_metrics.nds_churn",
             owner_args=["--owner", o.owner],
             env={"CHURN_SHEET_ID": o.sheet_id},
             dry_flag="--dry-run", post_flag="--live"),
        # 🏆 Team Leaderboard — reps in rep-tier sections by customers, lines
        # sold and revenue, week to date (Monday: last week's final). The page
        # Carlos's NDS Metrics thread carries for this owner, in his own thread
        # (Khalil 2026-12-17). Every NDS office (Megan, same day).
        dict(slug="team_leaderboard", label="🏆 Team Leaderboard",
             module="automations.office_metrics.nds_orderlog",
             owner_args=["--owner", o.owner, "--board", "team_leaderboard"], env={},
             dry_flag="--dry-run", post_flag="--live"),
        # 🆕 Rep Activations — the house two-week Posted/Pending/Total/Canceled
        # summary (rep_activations pipeline), built from the NDS ORDER LOG current
        # window. slug 'rep_activations' (NOT 'activations') dodges the
        # OWNER_KEY_TO_SLUG activations->order_log override mapping.
        dict(slug="rep_activations", label="🆕 Rep Activations",
             module="automations.office_metrics.nds_orderlog",
             owner_args=["--owner", o.owner, "--board", "rep_summary"], env={},
             dry_flag="--dry-run", post_flag="--live"),
        # ⏳ Pending Orders — every pending wireless line in the Rep
        # Activations window (posted/canceled/disconnected left out) with the
        # customer's name + number, grouped by rep, so the rep can chase it
        # (Colten 2026-10-26; Megan: "everyone in NDS").
        dict(slug="pending_orders", label="⏳ Pending Orders",
             module="automations.office_metrics.nds_orderlog",
             owner_args=["--owner", o.owner, "--board", "pending_orders"], env={},
             dry_flag="--dry-run", post_flag="--live"),
        # 📈 Activation Rate by Rep — 3 images (10-19 / 20-29 / 30-60 days),
        # reps x last 7 days, from Dylan's Tableau New/Port trailing rate via
        # the 'NDS Activation Log' that nds_activation_rate fills each morning
        # (Raf + Dylan 2026-11-11, replaces Megan's order-log board of
        # 2026-10-05). An owner outside the 3 NDS captainships isn't in that
        # Tableau view, so they keep the old order-log board.
        (dict(slug="activation_rate", label="📈 Activation Rate by Rep",
              module="automations.office_metrics.nds_orderlog",
              owner_args=["--owner", o.owner, "--board", "activation_rate"], env={},
              dry_flag="--dry-run", post_flag="--live")
         if o.key in _ACT_RATE_ORDER_LOG_OFFICES else
         dict(slug="activation_rate", label="📈 Activation Rate by Rep",
              module="automations.nds_activation_rate.slack_board",
              owner_args=["--owner", o.owner], env={},
              dry_flag="--dry-run", post_flag="--live")),
        # 📋 Order Log — the raw wireless order list (kept SEPARATE from Rep
        # Activations per Megan 2026-08-07; every office shows both). Same current
        # window pull.
        dict(slug="order_log", label="📋 Order Log",
             module="automations.office_metrics.nds_orderlog",
             owner_args=["--owner", o.owner, "--board", "order_log"], env={},
             dry_flag="--dry-run", post_flag="--live"),
        dict(slug="cancels", label="🚫 Canceled Orders",
             module="automations.office_metrics.nds_orderlog",
             owner_args=["--owner", o.owner, "--board", "cancels"], env={},
             dry_flag="--dry-run", post_flag="--live"),
        # ❎ Disconnected Orders — wireless (Raf's list). Same ORDER LOG pull,
        # status='Disconnected'. Skips when empty. (6+ days dropped: wireless ships
        # immediately, no scheduled-out installs.)
        dict(slug="disconnects", label="❎ Disconnected Orders",
             module="automations.office_metrics.nds_orderlog",
             owner_args=["--owner", o.owner, "--board", "disconnects"], env={},
             dry_flag="--dry-run", post_flag="--live"),
    ]


def metrics_for(o: Office) -> list[dict]:
    """The eight metrics for one office, built from its config. Shape is identical
    across offices — only the env values (views/sheet/owner) come from `o`."""
    if o.nds:                       # NDS owners get a distinct NDS-sourced set
        return _nds_metrics(o)
    boards = [
        dict(slug="order_log", label="📋 Order Log / 🆕 Rep Activations",
             module="automations.uploaded.order_log",
             owner_args=["--owner", o.owner],
             # HARVEST_VERBOSE so tomorrow's log shows "served from cache" and we
             # can confirm the canary actually read cache (not just ran clean).
             env=({"HARVEST_MODE": "on", "HARVEST_VERBOSE": "1"}
                  if o.key in _HARVEST_ORDER_LOG_OFFICES else {}),
             dry_flag="--no-slack", post_flag=None),
        # 📆 Activations Scheduled Today — today's installs by rep with the
        # customer's phone, so reps call them the same day. Raf approved it
        # 2026-11-10 for his thread; Eve the same day: every office. One
        # org-wide ORDER LOG pull per machine per morning (cached in pull.fetch).
        dict(slug="activations_today", label="📆 Activations Scheduled Today",
             module="automations.activations_today.run",
             owner_args=["--owner", o.owner], env={},
             dry_flag=None, post_flag="--post-slack"),
        dict(slug="sales_6plus", label="📅 Sales Scheduled 6+ Days Out",
             module="automations.scheduled_6_days_out.run",
             owner_args=["--owner", o.owner], env={},
             dry_flag="--dry-run", post_flag="--post-slack"),
        dict(slug="cancels", label="🚫 Canceled Orders",
             module="automations.canceled_orders.run",
             owner_args=["--owner", o.owner], env={},
             dry_flag="--dry-run", post_flag=None),
        dict(slug="ongoing_cancel", label="🔁 Ongoing Cancel",
             module="automations.ongoing_cancel.run", owner_args=[],
             # Once proven, pulls the shared ALL-OFFICE cancel view and slices to
             # this office's owner (recompute rate from summed counts) — no
             # per-office cancel view needed. Else the office's own view.
             env=({"ONGOING_CANCEL_VIEW_URL": _off.ALL_OFFICE_CANCEL_VIEW,
                   "ONGOING_CANCEL_SLICE_OWNER": o.owner}
                  if _off.CANCEL_USE_ALL_OFFICE else
                  {"ONGOING_CANCEL_VIEW_URL": o.view_ongoing_cancel}),
             dry_flag="--dry-run", post_flag=None),
        dict(slug="disconnects", label="❎ Disconnected New Internets",
             module="automations.disconnects.run",
             owner_args=["--owner", o.owner], env={},
             dry_flag="--dry-run", post_flag=None),
        dict(slug="churn", label="🌐 New Internet + 📊 Wireless Churn",
             module="automations.churn.run", owner_args=[],
             # Once proven, churn pulls the two shared ALL-OFFICE views and slices
             # to this office's owner (CHURN_SLICE_OWNER) — no per-office churn
             # views needed. Else the office's own INT<Office>/Wireless<Office>.
             # CHURN_NI_TAB/_WL_TAB: the office's own tab labels when its sheet
             # uses the "Lucy ..." template; empty for the "Local Office - ..."
             # offices, where the fill falls back to its default name.
             env=({"CHURN_NI_VIEW_URL": _off.ALL_OFFICE_CHURN_NI,
                   "CHURN_WL_VIEW_URL": _off.ALL_OFFICE_CHURN_WL,
                   "CHURN_SLICE_OWNER": o.owner,
                   "CHURN_SHEET_ID": o.sheet_id,
                   "CHURN_NI_TAB": o.churn_ni_tab, "CHURN_WL_TAB": o.churn_wl_tab}
                  if _off.CHURN_USE_ALL_OFFICE else
                  {"CHURN_NI_VIEW_URL": o.view_churn_ni,
                   "CHURN_WL_VIEW_URL": o.view_churn_wl,
                   "CHURN_SHEET_ID": o.sheet_id,
                   "CHURN_NI_TAB": o.churn_ni_tab, "CHURN_WL_TAB": o.churn_wl_tab}),
             dry_flag="--dry-run", post_flag=None),
        # ONE combined post since Raf's Loom 2026-08-22: the Total Knocks
        # board carries Gaps + Total Gaps, no separate Time Gaps image.
        dict(slug="knocks_gaps", label="🚪 Total Knocks (with Time Gaps)",
             module="automations.rashad_metrics.knocks_run", owner_args=[],
             # knocks_pull reads KNOCKS_OFFICE first (office-agnostic), then the
             # legacy RASHAD_KNOCKS_OFFICE. Use the agnostic one for every office.
             # KNOCKS_OFFICE_KEY: see the NDS knocks_gaps entry above. Same
             # source selection, same two env vars, deliberately identical --
             # test_knocks_source_parity pins that these two stay in step.
             env={"KNOCKS_OFFICE": o.knocks_office,
                  "KNOCKS_OFFICE_KEY": o.key},
             # This is the only metric that scrapes ownerville (impersonate →
             # Disposition + Time Tracker). That scrape intermittently times out
             # and, being one subprocess, drops BOTH Knocks + Time Gaps at once
             # with no auto-retry (2026-07-21: 4/7 offices lost both).
             #
             # AN ECO-ENROLLED OFFICE NO LONGER TAKES THAT RISK: its own laptop
             # already relayed this exact pair of tables, and knocks_relay
             # serves them instead — no impersonation happens for that office
             # at all. The scrape stays for everyone else and for any day the
             # relay cannot vouch for, so this retry is still the thing that
             # saves them. One fresh-subprocess re-attempt in-run so a
             # first-pass flake self-heals before the thread is finalized.
             # SAFE to retry: knocks_run exits non-zero ONLY when the pull
             # raises — which is before any Slack post — so a re-attempt can't
             # double-post an image that already landed.
             retry_on_fail=1,
             dry_flag="--dry-run", post_flag="--live"),
        _knocks_week(o),
        dict(slug="abp", label="💳 New Internet ABP %",
             module="automations.new_internet_abp.run", owner_args=[],
             # ABP filters by owner, so once proven it pulls ONE shared all-office
             # view (deduped across offices) instead of a per-office view.
             env={"ABP_NI_VIEW_URL": (_off.ALL_OFFICE_ABP_VIEW
                                      if _off.ABP_USE_ALL_OFFICE else o.view_abp),
                  "ABP_SHEET_ID": o.sheet_id,
                  "ABP_OWNER": o.owner.upper(), "ABP_SUBTITLE": o.label,
                  # office's own ABP tab label ("Lucy ..." template); empty →
                  # the fill's default "Local Office - New Internet ABP%".
                  "ABP_TAB": o.abp_tab,
                  "PAUSE_WHEN_NO_SALES": "1" if o.pause_when_no_sales else ""},
             dry_flag="--dry-run", post_flag=None),
        dict(slug="tableau_shot", label="📸 Tableau Metrics",
             module="automations.office_metrics.metrics_shot",
             # Screenshot of the ATT TRACKER 2.1 Metrics view SCOPED to this
             # office's owner (Raf 2026-07-16; filter proven on Rashad). Posts
             # into the office thread via the same METRICS_CHANNEL_ID/HEADER_LABEL
             # env every metric inherits, so no per-office wiring.
             owner_args=["--owner", o.owner],
             env={"PAUSE_WHEN_NO_SALES": "1" if o.pause_when_no_sales else ""},
             dry_flag="--dry-run", post_flag="--live"),
    ]
    # 📈 Activation Rate by Rep — 2 images (0-30 / 30-60), reps x last 7 days,
    # from the 'Fiber Activation Log' that fiber_activation_rate fills each
    # morning (Raf 2026-11-12, at Haytham's). Every Fiber office (Eve 11/12).
    if _gets_fiber_act_rate(o):
        boards.append(dict(slug="activation_rate", label="📈 Activation Rate by Rep",
                           module="automations.fiber_activation_rate.slack_board",
                           owner_args=["--owner", o.owner, "--real"], env={},
                           dry_flag="--dry-run", post_flag="--live"))
    return boards


def default_metrics(o: Office, _full: "list | None" = None) -> list:
    """The boards this office posts, before a Thread Builder plan. One place,
    because icd_alerts.knocks_morning asks it which offices get knocks here."""
    _full = metrics_for(o) if _full is None else _full
    enrolled = _off.ONBOARDED_EXTRA.get(o.key, {}).get("enrolled_reports") or []
    if o.key in _off.SECTION_OVERRIDES:
        want = {OWNER_KEY_TO_SLUG.get(k, k) for k in _off.SECTION_OVERRIDES[o.key]}
        default = [m for m in _full if m["slug"] in want]   # empty => posts nothing
    elif enrolled:
        enrolled_slugs = {OWNER_KEY_TO_SLUG.get(k, k) for k in enrolled}
        # Boards added after an office enrolled ride along with the board they
        # belong to — the enrollment list was "everything" on the day it was
        # written. Activations Scheduled Today goes wherever the Order Log goes
        # (Eve 2026-11-10: every office).
        if "order_log" in enrolled_slugs:
            enrolled_slugs.add("activations_today")
        if _gets_fiber_act_rate(o):
            enrolled_slugs.add("activation_rate")
        default = [m for m in _full if m["slug"] in enrolled_slugs] or _full
    else:
        default = _full
    return _pair_knocks(default, _full)


def _problems_for(office: str, problems: list) -> list:
    """The validate() problems that involve `office`: ones it leads ("key: …")
    or that name it as the other party ("… already used by 'key'")."""
    k = (office or "").strip().lower()
    return [p for p in problems
            if p.lower().startswith(k + ":") or "'%s'" % k in p.lower()
            or " %s)" % k in p.lower() or " %s," % k in p.lower()]


def _metric_cmd(m: dict, *, live: bool) -> list[str]:
    cmd = [sys.executable, "-u", "-m", m["module"], *m["owner_args"]]
    flag = m.get("post_flag") if live else m.get("dry_flag")
    if flag:
        cmd.append(flag)
    return cmd


# Owner-facing ReportKind keys → this runner's metric slugs. Several runner
# metrics BUNDLE two owner concepts into one post — Order Log carries Rep
# Activations, and one Churn post carries both New-Internet and Wireless — so
# multiple keys map to one slug. A channel that asks for EITHER half gets the whole
# combined post (the metrics can't be split; they're one subprocess/one message).
# Keys already equal to a runner slug (and raw slugs) pass through unchanged.
OWNER_KEY_TO_SLUG = {
    "knocks": "knocks_gaps",
    "activations": "order_log",
    "churn_ni": "churn",
    "churn_wl": "churn",
}


def _plan_slugs(plan) -> set:
    """Translate a plan's owner ReportKind keys (or raw runner slugs) to the runner
    slugs used by metrics_for. Unknown values pass through as-is."""
    out = set()
    for k in (plan.get("slugs") or plan.get("report_keys") or []):
        out.add(OWNER_KEY_TO_SLUG.get(k, k))
    if "knocks_gaps" in out:
        out.add("knocks_week")
    return out


def build_destinations(o, wired, target_chan, to_named, *, manual_channel):
    """Where this office's metrics post. Returns (destinations, skipped).

    Default (no channel_plans, or a manual --channel override): ONE destination —
    the office's channel with EVERY wired metric (byte-identical to the old path).
    With channel_plans and no manual override: one destination PER plan, each
    carrying only the wired metrics whose slug is in that plan (the fan-out).

    Each destination: {"channel_id","channel_name","header_label","metrics"}.
    `skipped` is [(channel_name, sorted_slugs)] for plans that matched no wired
    metric (e.g. an --only retry filtered them all out) — the caller logs them.
    Pure (no I/O) so it unit-tests without a Slack/Tableau session.
    """
    plans = tuple(getattr(o, "channel_plans", ()) or ())
    if plans and not manual_channel:
        destinations, skipped = [], []
        for p in plans:
            slugs = _plan_slugs(p)
            subset = [m for m in wired if m["slug"] in slugs]
            if not subset:
                skipped.append((p.get("channel_name") or p.get("channel_id"),
                                sorted(slugs)))
                continue
            destinations.append({
                "channel_id": p["channel_id"],
                "channel_name": p.get("channel_name") or p["channel_id"],
                "header_label": p.get("header_label") or o.header_label,
                "metrics": subset})
        return destinations, skipped
    return [{
        "channel_id": target_chan,
        "channel_name": (o.channel_name if to_named else f"DM/{target_chan}"),
        "header_label": o.header_label,
        "metrics": wired}], []


def _channel_block_reason(client, channel_id: str) -> str:
    """"" if this token can post to `channel_id`, else a one-line WHY + fix.

    A READ-ONLY preflight (conversations.info) run once per destination before any
    Tableau work. Two things it buys (2026-08-13, Drew/Precision Management):

    1. SPEED + a usable alert. Drew's office reported "0/4 metrics posted" after
       every metric pulled Tableau for minutes and only then died at the post —
       four times over, ~20 wasted minutes, and the alert said "churn,
       rep_activations, order_log, cancels failed" when the real cause was one
       channel Lucy can't reach. Now the run says so in seconds, and the note
       carries the actual fix (invite her) instead of four metric names.
    2. It distinguishes the two failures that look identical from a log:
       `not_in_channel` / `channel_not_found` = MEMBERSHIP (invite the posting
       account to that channel) vs anything else = a real error worth reading.
       For a PRIVATE channel a non-member gets `channel_not_found` — Slack won't
       admit it exists — so that code does NOT mean the id is wrong.

    Never raises and never blocks on doubt: any unexpected exception returns ""
    (proceed as before), because a preflight that guesses wrong must not be the
    thing that stops a healthy office from posting."""
    try:
        info = client.conversations_info(channel=channel_id)["channel"]
    except Exception as e:                        # noqa: BLE001
        data = getattr(getattr(e, "response", None), "data", {}) or {}
        code = data.get("error") or ""
        if code in ("not_in_channel", "channel_not_found"):
            return (f"{code} — the posting account can't reach {channel_id}. "
                    f"Invite it to that channel (a PRIVATE channel returns "
                    f"channel_not_found to non-members, so this is membership, "
                    f"not a bad id).")
        if code == "is_archived":
            return f"is_archived — {channel_id} is archived; nothing can post there."
        return ""                                 # unknown → let the run proceed
    if info.get("is_archived"):
        return f"is_archived — #{info.get('name')} is archived; nothing can post."
    if info.get("is_private") and info.get("is_member") is False:
        return (f"not a member of #{info.get('name')} ({channel_id}) — invite "
                f"the posting account to that channel.")
    return ""


CHANNEL_UNREACHABLE_PREFIX = "channel unreachable: "


def _collapse_blocked_failures(results, blocked_channels):
    """(display_failed, remediation) — what the ALERT should say.

    WHY (Megan 2026-08-24). The preflight above already knew the truth and the
    run still shouted the wrong thing at the channel. Drew's office posted
    "*drew_metrics* dropped 5 sections this run" every day from 8/19 to 8/23,
    listing TeleMapper Knocks, Wireless Churn, Rep Activations, Order Log and
    Canceled Orders — five healthy metrics, none of which was broken. Lucy just
    isn't in `C0A7871FAUV`. Reading that list, nobody would guess the fix is one
    Slack invite; the preflight's own note explaining exactly that was appended
    at the tail of the manifest note, well past where anyone stops reading.

    So a failure that is really a blocked destination collapses to ONE line per
    CHANNEL, and the invite becomes structured `remediation` (the Hub's
    failure-help callout) instead of prose. Metrics that failed for their own
    reasons are still listed by name — a blocked channel must never become a
    place where real breakage hides."""
    blocked_names = {cname for cname, _cid, _why in blocked_channels}
    genuinely_failed, blocked_seen = [], []
    for chan_name, _slug, label, ok, note in results:
        if ok:
            continue
        if chan_name in blocked_names and str(note).startswith(
                CHANNEL_UNREACHABLE_PREFIX):
            if chan_name not in blocked_seen:
                blocked_seen.append(chan_name)
        elif label not in genuinely_failed:
            genuinely_failed.append(label)

    if not blocked_seen:
        return list(dict.fromkeys(
            label for _c, _s, label, ok, _n in results if not ok)), None

    n_by_chan = {c: sum(1 for r in results if r[0] == c and not r[3])
                 for c in blocked_seen}
    display = [f"{c} — Lucy can't post here ({n_by_chan[c]} metric(s) held)"
               for c in blocked_seen] + genuinely_failed
    fix = ("Invite the posting account to "
           + ", ".join(f"{cname} ({cid})" for cname, cid, _w
                       in blocked_channels if cname in blocked_seen)
           + ". Nothing else needs re-running — the metrics were never pulled, "
             "and the next scheduled run posts them once she's in.")
    return display, {
        "reason": "; ".join(f"{cname} ({cid}): {why}"
                            for cname, cid, why in blocked_channels
                            if cname in blocked_seen),
        "fix": fix,
        "message": ("This is a Slack membership problem, not a metrics problem. "
                    "A PRIVATE channel answers channel_not_found to non-members, "
                    "so it looks identical to a bad channel id from the log."),
    }


def _merge_only_rerun(o: Office, results, full_metrics, blocked_channels, *,
                      dest_desc: str, blocked_note: str) -> bool:
    """Fold an `--only` LIVE re-run's outcome into TODAY's manifest, rewriting only
    the metrics it actually ran. Returns True when it wrote.

    WHY (Eve 2026-08-24, rashad_metrics churn). A full run writes the office's
    whole verdict; an `--only` run wrote NOTHING, on the sound principle that a
    partial run can't speak for the whole office. The hole that leaves: the
    orchestrator's auto-retry (_retry_incomplete_parts) runs the manifest's own
    retry_args, and those are ALWAYS `--only <failed slugs>`. So the retry could
    never clear the flag it was retrying — it re-ran churn, churn posted all 8
    boards, and reconcile then re-read the same untouched manifest, kept the
    report INCOMPLETE and fired an alert whose log tail ended in "All wired
    metrics ok". Every recovered flake cried wolf. Same for the Hub's "Retry
    failed only" button and a hand `lucy rerun ... --only`.

    The principle survives, because this only EDITS a verdict that already exists
    from TODAY: no manifest (or one from an earlier day) and it writes nothing, so
    a partial run still never invents an office-wide verdict out of nothing.

    Sits out two cases rather than guess:
      - a BLOCKED-CHANNEL verdict (manifest carries remediation, or this run hit
        one). That failure collapses to one line per channel, not per metric, and
        its own remediation says re-running is not the fix — an invite is.
      - anything with no per-metric labels to match on."""
    from automations.shared import run_manifest as _rm
    m = _rm.read_manifest(o.report_id)
    if not m or (m.get("run_ts") or "")[:10] != dt.date.today().isoformat():
        return False
    if m.get("remediation") or blocked_channels:
        return False

    label_to_slug = {x["label"]: x["slug"] for x in full_metrics}
    ran_labels = {label for _c, _s, label, _ok, _n in results}
    now_failed = {label for _c, _s, label, ok, _n in results if not ok}

    # Labels this run didn't touch keep the full run's verdict verbatim; the ones
    # it did run are overwritten by what it just proved.
    failed_labels = [l for l in (m.get("failed") or [])
                     if l not in ran_labels or l in now_failed]
    failed_labels += [l for l in now_failed if l not in failed_labels]
    ok_labels = [l for l in (m.get("succeeded") or []) if l not in failed_labels]
    ok_labels += [l for l in ran_labels
                  if l not in failed_labels and l not in ok_labels]

    failed_slugs = list(dict.fromkeys(label_to_slug.get(l, l)
                                      for l in failed_labels))
    retry = ["--office", o.key, "--live"]
    # The "🔁 copy → #channel" row has no metric behind it, so it can never be an
    # --only target (same rule as email_digest in the full-run path above).
    _retry_slugs = [sl for sl in failed_slugs if not sl.startswith(MIRROR_LABEL)]
    if _retry_slugs:
        retry += ["--only", ",".join(_retry_slugs)]
    elif failed_slugs:
        retry = []
    total = len(failed_labels) + len(ok_labels)
    _rm.write_manifest(
        o.report_id, failed=failed_labels, succeeded=ok_labels,
        retry_args=retry, kind="metric",
        note=(f"{len(ok_labels)}/{total} metrics posted to {dest_desc}"
              + (f"; failed: {', '.join(failed_slugs)}" if failed_slugs else "")
              + (f"; {blocked_note}" if blocked_note else "")))
    # The merged verdict DOES speak for the whole office — it is the full run's,
    # corrected by what this re-run proved — so the Hub checklist row moves too.
    _record_office_status(
        o, ok=not failed_slugs,
        error=("; ".join(failed_labels) if failed_labels else ""))
    print(f"\n  manifest merged: {len(ok_labels)}/{total} ok"
          + (f"; still failed: {', '.join(failed_slugs)}" if failed_slugs
             else " — office is CLEAN"), flush=True)
    return True


# Slug + label for the "did the copy land?" row. Not a metric: it is never a
# valid `--only` target, so it is filtered out of retry_args the same way
# email_digest is (a retry that matches no metric pulls nothing and posts
# nothing).
MIRROR_SLUG = "mirror_copy"
MIRROR_LABEL = "🔁 copy → "


def _mirror_env(o: Office, *, manual_channel: bool) -> list:
    """The extra channel ids this office's posts are COPIED into, and the env the
    metric subprocesses read to do it (METRICS_MIRROR_CHANNELS).

    Empty for a manual --channel override: that flag means "put this run in one
    named place" (a backfill of the channel that missed), and a mirror would put
    it in two."""
    if manual_channel or getattr(o, "emails_only", False):
        return []
    return _off.extra_channel_ids(o.key)


# ---- The copy check is the LAST thing a run does, and the board it is most
# likely to call missing is the one posted seconds earlier. Slack returns from
# files_upload_v2 when the UPLOAD finishes and posts the share message once it
# has finished PROCESSING the file (the same lag wait_for_share exists for), so
# a thread read fired immediately after the last mirror upload can come back
# without it. PROVEN on trang 2026-09-27: the primary got
# ":camera_with_flash: Tableau Metrics" at ...480.50, the copy landed in
# #freshsuccess-team at ...482.83, and this check had already called it missing
# — an incident for a board that was in the channel the whole time.
#
# So a gap is only a gap once it SETTLES: re-read the short channels until the
# window closes. Costs nothing on a clean run (the first pass finds nothing and
# returns), and only the already-failing path waits.
_MIRROR_SETTLE_S = 30.0
_MIRROR_SETTLE_POLL_S = 3.0


def _mirror_gaps(client, primary_chan: str, mirror_ids: list, today: dt.date,
                 *, settle_s: float = _MIRROR_SETTLE_S):
    """Boards that reached the primary thread but NOT its copy in each mirror
    channel: [(channel_id, [missing first lines])].

    Read-only, and deliberately after the metrics rather than inside them: each
    post already mirrors itself and prints loudly when that fails, but the metric
    subprocess still exits 0, so without this check a channel could quietly miss
    boards while the run reported green [[feedback_green_means_delivered]].
    Raises nothing the caller must handle — a check that can't read is reported
    as unknown, never as a failure."""
    from automations.shared import slack_metrics_post as smp

    def _keys(channel: str, ts: str) -> list:
        msgs = client.conversations_replies(
            channel=channel, ts=ts, limit=200).get("messages") or []
        return [k for k in (smp._norm_first_line(m.get("text", ""))
                            for m in msgs[1:]) if k]

    ts = smp.find_metrics_thread_ts(client, today, channel_id=primary_chan)
    deadline = time.monotonic() + max(0.0, settle_s)
    pending = list(mirror_ids)
    gaps: list = []
    while True:
        # `want` is re-read every round, not frozen on the first pass: a primary
        # board still settling at that moment would drop out of the wanted set
        # and take a REAL gap for it with it — the false-green direction, which
        # is the worse way to be wrong [[feedback_green_means_delivered]].
        want = _keys(primary_chan, ts)
        gaps, still = [], []
        for dst in pending:
            twin = smp._mirror_thread_ts(client, primary_chan, ts, dst, today,
                                         create=False)
            if not twin:
                gaps.append((dst, ["(no copy of today's thread at all)"]))
                still.append(dst)
                continue
            have = set(_keys(dst, twin))
            missing = [k for k in dict.fromkeys(want) if k not in have]
            if missing:
                gaps.append((dst, missing))
                still.append(dst)
        if not still or time.monotonic() >= deadline:
            return gaps
        print(f"  … copy check: {len(still)} channel(s) short — re-reading in "
              f"{_MIRROR_SETTLE_POLL_S:.0f}s (Slack may still be posting the "
              f"last file)", flush=True)
        pending = still
        time.sleep(_MIRROR_SETTLE_POLL_S)


def _run_one(label: str, cmd: list[str], env: dict) -> tuple[bool, str]:
    print(f"\n{'='*70}\n▶  {label}\n   {' '.join(cmd)}\n{'='*70}", flush=True)
    started = time.monotonic()
    timeout_s = ORDER_LOG_TIMEOUT_S if "Order Log" in label else PER_METRIC_TIMEOUT_S
    try:
        result = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env,
                                timeout=timeout_s)
        elapsed = time.monotonic() - started
        if result.returncode == 0:
            return True, f"{elapsed:5.0f}s"
        if result.returncode == 75:
            # order_log_hold: data behind -> notice posted, numbers held. Not
            # posted, so it stays a miss and the part-retry re-pulls it.
            return False, f"⏳ HELD — Order Log data behind (exit 75 after {elapsed:.0f}s)"
        return False, f"exit {result.returncode} after {elapsed:.0f}s"
    except subprocess.TimeoutExpired:
        return False, f"TIMED OUT after {timeout_s//60}m"
    except Exception as e:                      # noqa: BLE001
        return False, f"launch error: {e}"


def _prove_abp(office_key: str, *, headless: bool = False) -> int:
    """Pull the office's per-office ABP view AND the shared all-office view under
    one session, filter BOTH to the office's owner, and diff. The all-office
    slice must byte-match the per-office pull before we trust it. No post."""
    import tempfile
    from pathlib import Path
    from automations.shared.tableau_patchright import tableau_session
    from automations.new_internet_abp import pull as abp_pull

    o = _off.get(office_key)
    d = Path(tempfile.gettempdir())
    print(f"=== ABP all-office proof — office={office_key} owner={o.owner!r} ===",
          flush=True)
    print(f"  per-office view: {o.view_abp}", flush=True)
    print(f"  all-office view: {_off.ALL_OFFICE_ABP_VIEW}", flush=True)
    with tableau_session(headless=headless, allow_form_login=False,
                         verbose=True) as page:
        per_csv = abp_pull.fetch_crosstab(d / f"abp_per_{office_key}.csv",
                                          view_url=o.view_abp, page=page)
        all_csv = abp_pull.fetch_crosstab(d / f"abp_all_{office_key}.csv",
                                          view_url=_off.ALL_OFFICE_ABP_VIEW, page=page)
    per = abp_pull.parse(per_csv, owner=o.owner)
    allo = abp_pull.parse(all_csv, owner=o.owner)

    same_total = per["office_total"] == allo["office_total"]
    all_reps = sorted(set(per["reps"]) | set(allo["reps"]))
    diffs = [r for r in all_reps if per["reps"].get(r) != allo["reps"].get(r)]
    print(f"\n  office_total  per-office: {per['office_total']}", flush=True)
    print(f"  office_total  all-office: {allo['office_total']}", flush=True)
    print(f"  reps: per-office={len(per['reps'])}  all-office(sliced)={len(allo['reps'])}",
          flush=True)
    for r in diffs[:12]:
        print(f"    ⚠ {r!r}: per={per['reps'].get(r)}  all={allo['reps'].get(r)}",
              flush=True)
    ok = same_total and not diffs
    print(f"\n  VERDICT [{office_key}]: "
          + ("IDENTICAL ✅ — safe to flip ABP to all-office"
             if ok else f"MISMATCH ❌ ({'' if same_total else 'office_total; '}"
                        f"{len(diffs)} rep diff) — do NOT flip"), flush=True)
    return 0 if ok else 1


def _inspect_cancel(office_key: str, view_override: str | None = None) -> int:
    """Read-only: pull the office's ongoing-cancel view and report its distinct
    owners + which owners carry a per-owner 'Total' subtotal row. If the office's
    view already shows MANY owners with per-owner Total rows, ongoing-cancel is
    sliceable (read the office's Total row, like ABP). If it shows one owner +
    only a Grand Total, the view is office-scoped and can't be sliced as-is."""
    import csv
    import tempfile
    from pathlib import Path
    from automations.ongoing_cancel import pull as oc_pull

    o = _off.get(office_key)
    oc_pull.VIEW_URL = view_override or o.view_ongoing_cancel
    print(f"=== inspect cancel view [{office_key}] ===\n  {oc_pull.VIEW_URL}",
          flush=True)
    out = Path(tempfile.gettempdir()) / f"oc_inspect_{office_key}.csv"
    oc_pull.fetch_crosstab(out, verbose=True)
    with open(out, "r", encoding="utf-16-le") as f:
        rows = list(csv.reader(f, delimiter="\t"))
    header = [h.lstrip("﻿").strip() for h in rows[0]]
    oi, ri = header.index("Owner Name"), header.index("Rep")
    owners: dict = {}
    total_owners: set = set()          # owner has a subtotal row (rep blank/Total)
    target = o.owner
    target_reps: dict = {}             # rep-value -> count, under the run office
    for r in rows[1:]:
        if len(r) <= ri:
            continue
        own = (r[oi] or "").strip()
        rep = (r[ri] or "").strip()
        if not own:
            continue
        owners[own] = owners.get(own, 0) + 1
        if rep in ("", "Total"):       # a subtotal-shaped row (blank OR 'Total')
            total_owners.add(own)
        if own.upper() == target.upper():
            target_reps[rep or "(blank)"] = target_reps.get(rep or "(blank)", 0) + 1
    print(f"\n  distinct owners: {len(owners)}", flush=True)
    for own, c in sorted(owners.items()):
        mark = "  [has subtotal row]" if own in total_owners else ""
        print(f"    {own!r}: {c} rows{mark}", flush=True)
    print(f"\n  rep values under {target!r} (the run office):", flush=True)
    for rep, c in sorted(target_reps.items()):
        flag = "  <<< SUBTOTAL row" if rep in ("(blank)", "Total") else ""
        print(f"    rep={rep!r}: {c}{flag}", flush=True)
    real = [x for x in owners if x != "Grand Total"]
    tgt_has = target in total_owners or target.upper() in {t.upper() for t in total_owners}
    print(f"\n  VERDICT: {'MULTI-OFFICE' if len(real) > 1 else 'SINGLE-OFFICE'}; "
          f"{len(total_owners)} owner(s) have a subtotal row; "
          f"{target} subtotal row: {'YES ✅' if tgt_has else 'NO ❌'}", flush=True)

    # Do the cells carry counts (cancels/orders) we can sum per office? Dump the
    # header + a couple raw rows under the run office so we can see the schema.
    print(f"\n  === HEADER ({len(header)} cols) ===", flush=True)
    for i, h in enumerate(header):
        print(f"    [{i}] {h!r}", flush=True)
    # Distinct MEASURE names (the column just after the color column) — this tells
    # us whether cancel/order COUNTS exist as summable measures (so we could
    # recompute the office rate like churn), or only the rate does.
    color_i = next((i for i, h in enumerate(header)
                    if h.startswith("Internet Cancel Color")), 2)
    mi = color_i + 1
    measures: dict = {}
    for r in rows[1:]:
        if len(r) > mi:
            measures[(r[mi] or "").strip()] = measures.get((r[mi] or "").strip(), 0) + 1
    print(f"\n  === distinct MEASURES (col [{mi}]) ===", flush=True)
    for m, c in sorted(measures.items()):
        print(f"    {m!r}: {c} rows", flush=True)
    # Dump EVERY measure row for one rep under the target that has non-blank data,
    # so we can see if counts are present + summable.
    print(f"\n  === all measure rows for one active rep under {target!r} ===",
          flush=True)
    picked = None
    for r in rows[1:]:
        if len(r) > mi and (r[oi] or "").strip().upper() == target.upper():
            rep = (r[ri] or "").strip()
            if rep and rep not in ("Total",) and any(c.strip() for c in r[mi+1:mi+4]):
                picked = rep
                break
    if picked:
        for r in rows[1:]:
            if (len(r) > mi and (r[oi] or "").strip().upper() == target.upper()
                    and (r[ri] or "").strip() == picked):
                print(f"    measure={r[mi]!r}  vals={r[mi+1:mi+5]}", flush=True)
    return 0


def _prove_churn(office_key: str) -> int:
    """For each churn view (NI + WL): pull the office's per-office view AND the
    shared all-office view sliced to the office's owner, parse both, and diff
    office_total + every rep. The slice must byte-match before we trust it."""
    import tempfile
    from pathlib import Path
    from automations.shared.tableau_patchright import tableau_session
    from automations.new_internet_churn import pull as ni_pull
    from automations.wireless_churn import pull as wl_pull

    o = _off.get(office_key)
    d = Path(tempfile.gettempdir())
    plan = [("New Internet", ni_pull, o.view_churn_ni, _off.ALL_OFFICE_CHURN_NI),
            ("Wireless", wl_pull, o.view_churn_wl, _off.ALL_OFFICE_CHURN_WL)]
    print(f"=== churn all-office proof — office={office_key} owner={o.owner!r} ===",
          flush=True)
    all_ok = True
    with tableau_session(allow_form_login=False, verbose=True) as page:
        for label, mod, per_view, all_view in plan:
            os.environ.pop("CHURN_SLICE_OWNER", None)     # per-office = no slice
            mod.VIEW_URL = per_view
            per_csv = mod.fetch_crosstab(d / f"churn_per_{label[:2]}_{office_key}.csv",
                                         page=page)
            per = mod.parse(per_csv)
            os.environ["CHURN_SLICE_OWNER"] = o.owner      # all-office = slice
            mod.VIEW_URL = all_view
            all_csv = mod.fetch_crosstab(d / f"churn_all_{label[:2]}_{office_key}.csv",
                                         page=page)
            allo = mod.parse(all_csv)
            os.environ.pop("CHURN_SLICE_OWNER", None)

            ot_same = per["office_total"] == allo["office_total"]
            rep_keys = sorted(set(per["reps"]) | set(allo["reps"]))
            rep_diffs = [k for k in rep_keys if per["reps"].get(k) != allo["reps"].get(k)]
            ok = ot_same and not rep_diffs
            all_ok &= ok
            print(f"\n  [{label}] office_total match: {ot_same}  "
                  f"reps per={len(per['reps'])} all={len(allo['reps'])}  "
                  f"rep diffs: {len(rep_diffs)}", flush=True)
            if not ot_same:
                print(f"     per office_total: {per['office_total']}", flush=True)
                print(f"     all office_total: {allo['office_total']}", flush=True)
            for k in rep_diffs[:6]:
                print(f"     ⚠ rep {k!r}: per={per['reps'].get(k)} all={allo['reps'].get(k)}",
                      flush=True)
            print(f"  VERDICT [{label}]: {'IDENTICAL ✅' if ok else 'MISMATCH ❌'}",
                  flush=True)
    print(f"\n=== CHURN PROOF [{office_key}]: "
          f"{'ALL IDENTICAL ✅ — safe to flip' if all_ok else 'MISMATCH ❌ — do NOT flip'} ===",
          flush=True)
    return 0 if all_ok else 1


def _prove_cancel(office_key: str) -> int:
    """Pull the office's per-office ongoing-cancel view AND the shared all-office
    view sliced to the office, parse both, and diff the reps + the recomputed
    office total. The slice must match the per-office view before we trust it."""
    import tempfile
    from pathlib import Path
    from automations.ongoing_cancel import pull as oc_pull

    o = _off.get(office_key)
    d = Path(tempfile.gettempdir())
    print(f"=== ongoing-cancel all-office proof — office={office_key} "
          f"owner={o.owner!r} ===", flush=True)
    os.environ.pop("ONGOING_CANCEL_SLICE_OWNER", None)      # per-office = no slice
    oc_pull.VIEW_URL = o.view_ongoing_cancel
    per = oc_pull.parse(oc_pull.fetch_crosstab(d / f"oc_per_{office_key}.csv"))
    os.environ["ONGOING_CANCEL_SLICE_OWNER"] = o.owner       # all-office = slice
    oc_pull.VIEW_URL = _off.ALL_OFFICE_CANCEL_VIEW
    allo = oc_pull.parse(oc_pull.fetch_crosstab(d / f"oc_all_{office_key}.csv"))
    os.environ.pop("ONGOING_CANCEL_SLICE_OWNER", None)

    # The two views may show different date WINDOWS (custom-view date filters), so
    # compare only the days they share — a window shift is benign, a value diff
    # on a shared day is a real slice error.
    print(f"\n  per-office days: {per['days']}", flush=True)
    print(f"  all-office days: {allo['days']}", flush=True)
    shared = [d for d in per["days"] if d in set(allo["days"])]
    print(f"  shared days: {shared}", flush=True)
    per_rows = {r["rep"]: r["per_day"] for r in per["rows"]}
    all_rows = {r["rep"]: r["per_day"] for r in allo["rows"]}

    def _on_shared(pd):
        return {d: pd[d] for d in shared if d in pd}
    gt_same = ({d: per["grand_total_per_day"].get(d) for d in shared}
               == {d: allo["grand_total_per_day"].get(d) for d in shared})
    keys = sorted(set(per_rows) | set(all_rows))
    row_diffs = [k for k in keys if _on_shared(per_rows.get(k, {}))
                 != _on_shared(all_rows.get(k, {}))]
    ok = bool(shared) and gt_same and not row_diffs
    print(f"\n  office total match (shared days): {gt_same}  reps per={len(per_rows)} "
          f"all={len(all_rows)}  rep diffs: {len(row_diffs)}", flush=True)
    if not gt_same:
        print(f"    per office total: "
              f"{ {d: per['grand_total_per_day'].get(d) for d in shared} }", flush=True)
        print(f"    all office total: "
              f"{ {d: allo['grand_total_per_day'].get(d) for d in shared} }", flush=True)
    for k in row_diffs[:6]:
        print(f"    ⚠ rep {k!r}: per={_on_shared(per_rows.get(k, {}))} "
              f"all={_on_shared(all_rows.get(k, {}))}", flush=True)
    print(f"\n=== CANCEL PROOF [{office_key}]: "
          f"{'IDENTICAL ✅ — safe to flip' if ok else 'MISMATCH ❌ — do NOT flip'} ===",
          flush=True)
    return 0 if ok else 1


def _inspect_churn(view_url: str) -> int:
    """Read-only: pull a churn view and dump its distinct ICD Owner Name (rep)
    values, so we can confirm it's genuinely all-office (contains Rashad, Aya,
    and the rest) before slicing it."""
    import csv
    import tempfile
    from pathlib import Path
    from automations.new_internet_churn import pull as ni_pull

    ni_pull.VIEW_URL = view_url
    print(f"=== inspect churn view ===\n  {view_url}", flush=True)
    out = Path(tempfile.gettempdir()) / "churn_inspect.csv"
    ni_pull.fetch_crosstab(out, verbose=True)
    with open(out, "r", encoding="utf-16-le") as f:
        rows = list(csv.reader(f, delimiter="\t"))
    header = [h.lstrip("﻿").strip() for h in rows[0]]
    oi = header.index("ICD Owner Name (rep)")
    ri = header.index("Rep Name")
    owners: dict = {}
    total_owners: set = set()          # owners with a per-office Rep Name=='Total' row
    for r in rows[1:]:
        if len(r) <= max(oi, ri):
            continue
        own = (r[oi] or "").strip()
        rep = (r[ri] or "").strip()
        if own:
            owners[own] = owners.get(own, 0) + 1
            if rep == "Total":
                total_owners.add(own)
    real = [o for o in owners if o not in ("Grand Total",)]
    print(f"\n  distinct ICD owners: {len(owners)}", flush=True)
    for who in ("Rashad Reed", "Aya Al-Khafaji", "Cyrus Wade", "Hammad Haque",
                "Muhammad UI Haque", "Kash Rai", "Akashdeep Rai",
                "Salik Mallick", "Muhammad Waqar"):
        present = any(o.upper() == who.upper() for o in owners)
        print(f"  {who}: {'PRESENT ✅' if present else 'absent'}", flush=True)
    # show the tail of the owner list — if truncated, later-alphabet names drop
    print(f"  owner sample (last 6): {sorted(owners)[-6:]}", flush=True)
    print(f"\n  owners with a per-office Total row: {len(total_owners)} "
          f"(of {len(real)} offices)", flush=True)
    print(f"  VERDICT: {'ALL-OFFICE' if len(real) > 1 else 'SINGLE-OFFICE'} "
          f"({len(real)} offices); "
          f"{'per-office Totals present → read directly' if len(total_owners) > 1 else 'no per-office Totals → recompute from reps'}",
          flush=True)
    return 0


def main(argv=None, *, office_key: str | None = None) -> int:
    ap = argparse.ArgumentParser(prog="office_metrics")
    ap.add_argument("--office", default=office_key,
                    help="office key (see offices.py). Required unless a shim "
                         "passed it in, or --all.")
    ap.add_argument("--all", action="store_true", dest="all_offices",
                    help="run EVERY office in offices.ORDER, in order, "
                         "continuing past one that fails. Powers the Hub card's "
                         "'Run All Offices' button. Each office still posts to "
                         "its OWN channel and writes its own manifest.")
    ap.add_argument("--live", action="store_true",
                    help="pull + POST to the office's channel as Lucy.")
    ap.add_argument("--dry-run", action="store_true",
                    help="pull + render, DO NOT post. Real Tableau pulls — run "
                         "on the mini.")
    ap.add_argument("--only", default=None, help="run a single metric by slug.")
    ap.add_argument("--thread-ts", default=None,
                    help="post into THIS existing header thread (its Slack ts) "
                         "instead of looking today's header up; for a recovery "
                         "when the header is there but can't be read back.")
    ap.add_argument("--force-header", action="store_true",
                    help="with --only: still open today's Metrics header thread "
                         "(same as METRICS_FORCE_HEADER=1). For a recovery that is "
                         "the day's FIRST post in a channel; reuses an existing "
                         "header, so it never posts a second one.")
    ap.add_argument("--resend-email", action="store_true",
                    help="EMAIL-ONLY OFFICES: re-send today's already-rendered "
                         "boards and do nothing else. For when the metrics were "
                         "fine and only the send failed — no Tableau pull, no "
                         "Sheet write, seconds instead of minutes.")
    ap.add_argument("--email-to", default=None,
                    help="EMAIL-ONLY OFFICES: send this run's digest to these "
                         "address(es) INSTEAD of the office's own — a REVIEW "
                         "copy. The office's owner is not mailed. Use it to see "
                         "a new office's first email before a customer does; "
                         "--channel is the Slack equivalent.")
    ap.add_argument("--channel", default=None,
                    help="override the destination (channel/DM id, or a comma-"
                         "separated list of user ids for a review group-DM).")
    ap.add_argument("--check", action="store_true",
                    help="validate the whole office table and exit (no pull, no "
                         "post).")
    ap.add_argument("--sync-header", action="store_true",
                    help="add a line to today's Metrics header for every board "
                         "already in its thread, then exit (no pull, no board "
                         "post; with --dry-run it only says what it would add).")
    ap.add_argument("--cold-test", action="store_true",
                    help="time a FIRST-office run without posting: like --dry-run "
                         "but with empty throwaway caches, so it downloads and "
                         "takes every picture again. Pictures run in the background.")
    ap.add_argument("--no-prewarm", action="store_true",
                    help="take the pictures in their own step, not in the background.")
    ap.add_argument("--fresh", action="store_true",
                    help="ignore the shared crosstab cache and re-pull every view "
                         "live (use if a cached org-wide pull went bad).")
    ap.add_argument("--prove-abp", action="store_true",
                    help="cell-for-cell proof that the shared all-office ABP view, "
                         "sliced to this office's owner, matches the office's "
                         "current per-office ABP view. No post. Run before "
                         "flipping ABP_USE_ALL_OFFICE on.")
    ap.add_argument("--inspect-cancel", action="store_true",
                    help="read-only: pull the ongoing-cancel view and dump its "
                         "distinct owners + which have a per-owner 'Total' "
                         "subtotal row (decides whether it's sliceable).")
    ap.add_argument("--cancel-view", default=None,
                    help="with --inspect-cancel: inspect THIS view URL instead of "
                         "the office's per-office view (e.g. an all-office "
                         "candidate).")
    ap.add_argument("--inspect-churn", default=None, metavar="VIEW_URL",
                    help="read-only: pull this churn view and dump its distinct "
                         "ICD Owner Name (rep) values (is it all-office?).")
    ap.add_argument("--prove-churn", action="store_true",
                    help="cell-for-cell proof that the all-office churn views "
                         "(NI + WL) sliced to this office match its per-office "
                         "views. No post. Run before flipping CHURN_USE_ALL_OFFICE.")
    ap.add_argument("--prove-cancel", action="store_true",
                    help="cell-for-cell proof that the all-office ongoing-cancel "
                         "view sliced to this office matches its per-office view. "
                         "No post. Run before flipping CANCEL_USE_ALL_OFFICE.")
    args = ap.parse_args(argv)
    # A queued `lucy rerun` can't set env vars, so the flag is the way a
    # recovery asks for the header (2026-11-11: trang moved to
    # #freshsuccess-team mid-day; every --only re-run failed on "couldn't find
    # today's header" because the header only existed in the archived channel).
    if getattr(args, "force_header", False):
        os.environ["METRICS_FORCE_HEADER"] = "1"

    # Structural guard FIRST — a duplicated channel or view URL (the copy-paste
    # mistake that cross-posts one office's numbers) aborts before anything runs.
    problems = _off.validate()
    if args.check:
        if problems:
            print("✗ office table INVALID:")
            for p in problems:
                print(f"   - {p}")
            return 1
        print(f"✓ office table OK — {len(_off.OFFICES)} office(s): "
              + ", ".join(f"{o.channel_name} ({k})"
                          for k, o in _off.OFFICES.items()))
        return 0
    # ONE BAD ROW MUST NOT STOP EVERY OFFICE (2026-10-21). The nightly
    # enrollment apply re-added Joseph Logan's email beside his Slack channel;
    # validate() flagged "joseph" and this refused EVERY office's run -- all 24
    # offices' daily metrics failed for one row. A problem that names a
    # DIFFERENT office is printed and skipped; only an office the problem
    # names refuses (a shared channel/view names both offices, so both still
    # refuse -- the cross-post guard is unchanged).
    if problems:
        mine = _problems_for(args.office, problems) if args.office else problems
        if mine:
            print("✗ REFUSING to run — office table is inconsistent:")
            for p in mine:
                print(f"   - {p}")
            return 2
        print("⚠ office table has problems in OTHER offices (not blocking "
              "%s):" % args.office)
        for p in problems:
            print(f"   - {p}")

    # --all: run every office, in registry order, continue-on-failure. Each
    # office is a FRESH main() call so it gets its own env/pull/manifest exactly
    # as the orchestrator runs it — no special-cased second code path to drift.
    if args.all_offices:
        if args.only:
            print("--all cannot be combined with --only (re-run one office's "
                  "metric from its own card button instead).")
            return 2
        mode_arg = ["--live"] if args.live else ["--dry-run"]
        passthru = (["--fresh"] if args.fresh else [])
        results: list[tuple[str, int]] = []

        # The main #alphalete-sales report first — it's Raf's local office, just
        # on its own older module (see MAIN_OFFICE_*). Run it exactly the way its
        # own card always did: live by default, --dry-run to opt out.
        print(f"\n{'=' * 62}\n=== raf — {MAIN_OFFICE_LABEL} → {MAIN_OFFICE_CHANNEL}"
              f"\n{'=' * 62}")
        try:
            main_args = [] if args.live else ["--dry-run"]
            rc = subprocess.run(
                [sys.executable, "-u", "-m", MAIN_OFFICE_MODULE] + main_args,
                cwd=str(REPO_ROOT), env=os.environ.copy()).returncode
        except Exception as e:  # noqa: BLE001 — must not kill the other offices
            print(f"✗ raf errored: {type(e).__name__}: {e}")
            rc = 1
        results.append(("raf", rc))
        if args.live:
            record_status(MAIN_OFFICE_LABEL, MAIN_OFFICE_CHANNEL, ok=(rc == 0),
                          error="" if rc == 0 else "see the run log")

        for key in _off.ORDER:
            o = _off.OFFICES[key]
            print(f"\n{'=' * 62}\n=== {key} — {o.label} → {o.channel_name}\n{'=' * 62}")
            try:
                rc = main(["--office", key] + mode_arg + passthru)
            except Exception as e:  # noqa: BLE001 — one office must not kill the rest
                print(f"✗ {key} errored: {type(e).__name__}: {e}")
                rc = 1
            results.append((key, rc))
        bad = [k for k, rc in results if rc != 0]
        print(f"\n=== ALL OFFICES: {len(results) - len(bad)}/{len(results)} clean ===")
        for k, rc in results:
            print(f"  {'✅' if rc == 0 else '❌'}  {k}")
        if bad:
            print(f"\n{len(bad)} office(s) had a miss: {', '.join(bad)}. Re-run "
                  f"just those from the card's per-office buttons.")
        print("=== done ===")
        return 1 if bad else 0

    if not args.office:
        print(f"--office is required (one of: {', '.join(_off.ORDER)}), or --all")
        return 2

    if args.prove_abp:
        return _prove_abp(args.office)
    if args.inspect_cancel:
        return _inspect_cancel(args.office, view_override=args.cancel_view)
    if args.inspect_churn:
        return _inspect_churn(args.inspect_churn)
    if args.prove_churn:
        return _prove_churn(args.office)
    if args.prove_cancel:
        return _prove_cancel(args.office)

    # Before a LIVE post, refresh thread_plans.json from the shared Thread Builder
    # sheet so today's thread matches the admin's latest edit. Best-effort — a
    # sheet hiccup leaves the committed plans in place and the report continues.
    if args.live:
        try:
            from automations.thread_builder import sync as _tb_sync
            _tb_sync.sync(verbose=False)
        except Exception:  # noqa: BLE001 — sync must never break the report
            pass

    o = _off.get(args.office)

    # Re-send only. Deliberately BEFORE any metric planning: this path must not
    # be able to pull, fill or render anything — its whole promise is that it
    # touches nothing but the mail.
    if args.resend_email:
        if not o.emails_only:
            print(f"--resend-email is for email-only offices; {o.key} posts to "
                  f"{o.channel_name}. Nothing to re-send.")
            return 2
        from automations.office_metrics import email_digest as _digest
        res = _digest.send_for_office(o, dry_run=not args.live)
        if res.get("ok"):
            print("=== done ===")
            return 0
        print(f"✗ {res.get('reason', 'send failed')}")
        return 1

    # REVIEW COPY. A live run is the only thing that builds an email — the
    # capture and the send are both gated on `mode == "live"` — so "let me see it
    # before the customer does" had no answer except mailing the customer. This
    # redirects the digest and NOTHING else: every board still pulls, renders and
    # fills the office's Sheet exactly as a real run does.
    review_to = [a.strip() for a in (args.email_to or "").replace(";", ",").split(",")
                 if a.strip()]
    if review_to:
        if not o.emails_only:
            print(f"--email-to is for email-only offices; {o.key} posts to "
                  f"{o.channel_name}. Use --channel instead.")
            return 2
        _bad = [a for a in review_to if "@" not in a]
        if _bad:
            print(f"--email-to: not an email address: {', '.join(_bad)}")
            return 2

    _full = metrics_for(o)          # every board this office CAN post (pre-override)
    # Per-office section control. A committed SECTION_OVERRIDES entry pins exactly
    # which boards this office posts and WINS over enrollment; an EMPTY entry means
    # the office posts NO metrics thread at all (the report doesn't fit it). Else an
    # office may enroll a SUBSET at onboarding (ONBOARDED_EXTRA enrolled_reports).
    # Absent from both — every hardcoded office, and any office enrolled in
    # everything — => all metrics, byte-identical to before this change. Keys are
    # owner ReportKind keys or runner slugs; both resolve through OWNER_KEY_TO_SLUG.
    default = default_metrics(o, _full)
    # Thread Builder: reorder / subset per this office's saved plan (thread_plans.json,
    # per-machine). No plan -> `default` order unchanged (exact no-op).
    from automations.shared import thread_plans as _tp
    metrics = _pair_knocks(
        _tp.resolve_sections("d2d", args.office, _full, default,
                             id_key="slug"), _full)
    target_chan = args.channel or o.channel_id

    # dry-run WINS if both are passed: `lucy rerun <id> --dry-run` appends
    # --dry-run onto the schedule's base --live, and dry-run is the safe default.
    if args.cold_test:
        args.dry_run = True      # never posts, whatever else was passed
    mode = "dry-run" if args.dry_run else ("live" if args.live else "plan")

    # --sync-header: today's header lists every board in its thread (Megan
    # 2026-12-17: Khalil's Team Leaderboard went into the thread after the
    # header was up). Nothing is pulled or posted; only the header is edited.
    if getattr(args, "sync_header", False):
        from automations.office_metrics import header_sync as _hs
        _dests, _skip = build_destinations(o, metrics, target_chan,
                                           target_chan == o.channel_id,
                                           manual_channel=bool(args.channel))
        _res = _hs.sync_office(_dests, [m["label"] for m in metrics
                                        if m["slug"] not in KNOCKS_SLUGS],
                               dry_run=(mode != "live"),
                               log=lambda x: print(x, flush=True))
        return 1 if "failed" in _res else 0

    wired = metrics
    # An office pinned to an empty SECTION_OVERRIDES posts NOTHING — no header, no
    # boards. A wireless-only office whose every board is N/A or blank should not
    # post an all-empty thread; its reporting lives elsewhere (its trackers).
    if not wired and not args.only:
        print(f"{o.label}: no metrics configured for this office — posting nothing.")
        return 0
    if args.only:
        # COMMA LIST. Selects from the FULL board list (`_full`), NOT the
        # override-filtered set — so a board can be dry-run for TESTING while the
        # office's committed override stays () (its live 4am run posts nothing).
        # This is what makes an empty-override office safe to build against: the
        # scheduled --live run (no --only) skips via the guard above; only an
        # explicit --only run touches a board. Retries also use --only (re-post
        # ONLY the missed metrics) — safe since they name boards already in-thread.
        wanted = [s.strip() for s in args.only.split(",") if s.strip()]
        wired = [m for m in _full if m["slug"] in wanted]
        unknown = [s for s in wanted if s not in {m["slug"] for m in _full}]
        if unknown or not wired:
            print(f"--only {args.only!r}: unknown slug(s) {unknown or wanted} "
                  f"(all: {[m['slug'] for m in _full]})")
            return 2

    to_named = (target_chan == o.channel_id)
    _dest = o.channel_name if to_named else f"DM/{target_chan}"
    # The banner is how a human confirms WHERE this run is about to send before
    # it sends. An email office has no channel, so printing the channel fields
    # left it reading "→  ()" — a destination of nothing, on the one line that
    # exists to show the destination.
    if o.emails_only:
        _dest_banner = ("REVIEW COPY → " + ", ".join(review_to)
                        + f"  (NOT {', '.join(o.email_to)})"
                        if review_to else dest_name_email(o))
        print(f"=== {o.label} daily metrics — owner={o.owner!r} → "
              f"{_dest_banner} — {mode.upper()} ===")
    else:
        print(f"=== {o.label} daily metrics — owner={o.owner!r} → {_dest} "
              f"({target_chan}) — {mode.upper()} ===")
        # The banner exists so a human can see WHERE this run sends before it
        # sends. A mirrored extra channel is part of that answer.
        _extra_now = _mirror_env(o, manual_channel=bool(args.channel))
        if _extra_now:
            print(f"    + copy → {', '.join(_off.extra_channel_names(o.key))} "
                  f"(mirrored from this same run)")
    for m in wired:
        print(f"   • {m['label']}  ({m['module']})")

    if mode == "plan":
        print(f"\n(plan only — nothing executed; {len(wired)} metric(s) ready)")
        print("\nRun --dry-run to pull (no post) on the mini, or --live to post "
              "as Lucy.")
        return 0

    # Share the org-wide crosstab pulls across offices: the FIRST office to pull a
    # given view (Order Log, Cancels, Disconnects, Scheduled-6+) downloads it; the
    # next office the same morning reads the dated cache and skips the browser. So
    # the org-wide pulls cost the same whether there are 2 offices or 20. Only the
    # 3 per-office ICD views (churn/ongoing_cancel/abp) still pull per office (each
    # is a distinct URL → its own cache key, no false sharing). --fresh forces a
    # live re-pull. See tableau_patchright._xtab_cache_*.
    # Cross-workspace posting: an office whose Slack channel lives in a DIFFERENT
    # workspace than AO (e.g. trang -> FRESH SUCCESS) posts with its OWN bot token,
    # kept in a file under ~/.config/recruiting-report/. Setting SLACK_USER_TOKEN
    # routes BOTH the in-process ensure_metrics_thread/auth-test below AND every
    # metric subprocess (they inherit base_env) through that token. Normal offices
    # unset it so they fall back to the machine's default AO 'Lucy' token file.
    if o.slack_token_file:
        _tok_path = (Path.home() / ".config" / "recruiting-report"
                     / o.slack_token_file)
        if _tok_path.exists():
            os.environ["SLACK_USER_TOKEN"] = _tok_path.read_text(
                encoding="utf-8-sig").strip()
        elif mode == "live":
            print(f"\n✗ --live can't post — {o.label} posts to {o.channel_name} "
                  f"in another Slack workspace and needs its bot token at "
                  f"{_tok_path}, which isn't on this machine. Install it and retry.")
            return 2
    else:
        os.environ.pop("SLACK_USER_TOKEN", None)

    # EMAIL-ONLY OFFICE. Its owner has no Slack (Joseph Logan / Logan Legacy
    # Group, Megan 2026-09-13), so there is no channel, no token and no thread.
    # Every metric still runs its FULL live path — Tableau pull, Sheet fill,
    # render — and METRICS_EMAIL_DIR makes the post helpers hand each finished
    # board to shared.metrics_email_capture instead of Slack. The whole set then
    # goes out as ONE email at the end of the run. This is NOT --dry-run:
    # --dry-run means don't do the work; this means do all of it and deliver it
    # somewhere else. Set before base_env is snapshotted — the metrics are
    # subprocesses, and the env is what crosses that boundary.
    email_dir = None
    if o.emails_only and mode == "live":
        from automations.office_metrics import email_digest as _digest
        email_dir = _digest.capture_dir(o.key)
        # Start the day's capture CLEAN on a full run. Otherwise a re-run mails
        # today's boards alongside the earlier attempt's copies of the same
        # boards and the owner has to work out which set is current. An --only
        # re-run is a top-up by definition, so it keeps what is already there.
        if not args.only and email_dir.exists():
            import shutil as _sh
            _sh.rmtree(email_dir, ignore_errors=True)
        email_dir.mkdir(parents=True, exist_ok=True)
        os.environ["METRICS_EMAIL_DIR"] = str(email_dir)
        print(f"  delivery: EMAIL → {', '.join(o.email_to)} "
              f"(no Slack channel; capture in {email_dir})")
    else:
        os.environ.pop("METRICS_EMAIL_DIR", None)

    # EXTRA CHANNELS = a COPY of this one run, not a second run. The ids go in
    # the env because the metrics are subprocesses, and the env is what crosses
    # that boundary (same reason METRICS_CHANNEL_ID does); slack_metrics_post
    # re-uploads each finished board from the file it just rendered. Set before
    # base_env is snapshotted. [[project_trang_fresh_success]]
    mirror_ids = _mirror_env(o, manual_channel=bool(args.channel))
    if mirror_ids:
        os.environ["METRICS_MIRROR_CHANNELS"] = ",".join(mirror_ids)
    else:
        os.environ.pop("METRICS_MIRROR_CHANNELS", None)

    base_env = dict(os.environ)
    # BEHIND = HELD (Raf 2026-09-29): the four sections built on the D2D Order
    # Log (order_log, sales_6plus, cancels, disconnects) hold with a one-line
    # notice instead of posting understated numbers when that export is stale.
    # Every other section is untouched. See shared/order_log_hold.py.
    from automations.shared import order_log_hold as _olh
    base_env[_olh.ENV] = "1"
    # Which office this is, for the hold's once-a-day notice key -- an email
    # office has no channel to tell two offices apart by.
    base_env[_olh.OFFICE_ENV] = o.key
    if not args.fresh:
        base_env["METRICS_XTAB_CACHE"] = str(
            REPO_ROOT / "output" / "metrics_xtab_cache")
    else:                               # the NDS order log keeps its own cache
        base_env["METRICS_NDS_ORDERLOG_FRESH"] = "1"
    if args.cold_test:
        import tempfile
        _cold = Path(tempfile.mkdtemp(prefix="metrics-cold-"))
        base_env["METRICS_XTAB_CACHE"] = str(_cold / "xtab")
        base_env["METRICS_SHOT_CACHE"] = str(_cold / "shots")
        print(f"  cold test: empty caches in {_cold}")

    if mode == "live" and not o.emails_only:
        from automations.shared import slack_metrics_post as smp
        try:
            tok = smp._load_token()
        except smp.SlackPostError as e:
            print(f"\n✗ --live can't post — no Slack token resolves: {e}")
            return 2
        try:
            import certifi, ssl
            from slack_sdk import WebClient
            client = WebClient(
                token=tok, ssl=ssl.create_default_context(cafile=certifi.where()))
            who = client.auth_test()
            print(f"  posting as: {who.get('user')} (team={who.get('team')})")
        except Exception as e:                  # noqa: BLE001
            print(f"✗ Slack token failed auth: {type(e).__name__}: {str(e)[:140]}")
            return 2

        # --channel as a comma-list of user ids → open a review group-DM.
        if "," in target_chan:
            users = [u.strip() for u in target_chan.split(",") if u.strip()]
            try:
                conv = client.conversations_open(users=",".join(users))
                target_chan = conv["channel"]["id"]
                print(f"  group DM opened for {len(users)} user(s) → {target_chan}")
            except Exception as e:              # noqa: BLE001
                print(f"✗ couldn't open group DM for {users}: "
                      f"{type(e).__name__}: {str(e)[:140]}")
                return 2

    # PREFLIGHT the mirror channels for the same reason the destinations get one:
    # if the posting account can't reach the copy's channel, say so in seconds
    # (and stop trying to upload into it once per board), instead of finding out
    # from the post-run gap check. A blocked mirror drops out of the env — the
    # office's own thread is unaffected — and is recorded so the run isn't green.
    blocked_mirrors: list = []
    if mode == "live" and mirror_ids and not o.emails_only:
        _reachable = []
        for _mid, _mname in zip(mirror_ids, _off.extra_channel_names(o.key)):
            _why = _channel_block_reason(client, _mid)
            if _why:
                print(f"\n⚠ copy to {_mname} ({_mid}) SKIPPED — {_why}")
                blocked_mirrors.append((_mname, _mid, _why))
            else:
                _reachable.append(_mid)
        mirror_ids = _reachable
        if mirror_ids:
            base_env["METRICS_MIRROR_CHANNELS"] = ",".join(mirror_ids)
            os.environ["METRICS_MIRROR_CHANNELS"] = ",".join(mirror_ids)
        else:
            base_env.pop("METRICS_MIRROR_CHANNELS", None)
            os.environ.pop("METRICS_MIRROR_CHANNELS", None)

    # ---- Destinations: normally ONE (the office's channel, all wired metrics).
    # An office with channel_plans FANS OUT — each plan is its own channel with
    # only that plan's metric slugs (e.g. cancels-only to a leaders channel).
    # Skipped when --channel forces a manual override (a review DM wants the whole
    # thread in one place). Empty channel_plans = exact prior single-channel path.
    if o.emails_only:
        # ONE destination, no fan-out: a fan-out splits metrics across CHANNELS,
        # and this office has an inbox, which is a single place by definition.
        destinations, skipped = [{
            "channel_id": "", "channel_name": "email: " + ", ".join(o.email_to),
            "header_label": o.header_label, "metrics": wired}], []
    else:
        destinations, skipped = build_destinations(
            o, wired, target_chan, to_named, manual_channel=bool(args.channel))
    for cname, slugs in skipped:
        print(f"  (channel {cname}: no wired metrics match {slugs} — skipped)")
    if not destinations:
        print("\nno channel-plan destinations match the wired metrics; nothing "
              "posted.")
        return 0

    if len(destinations) > 1:
        print(f"\n  fan-out → {len(destinations)} channels:")
        for d in destinations:
            print(f"    • {d['channel_name']} ({d['channel_id']}): "
                  f"{', '.join(m['slug'] for m in d['metrics'])}")

    if mode == "dry-run":
        print("\n⚠ --dry-run PULLS real Tableau data (no Slack post). Requires "
              "the ownerville/Tableau session (run on the mini).")

    # Post each destination: its own header thread (live) + only its metrics. Each
    # metric subprocess reads METRICS_CHANNEL_ID/METRICS_HEADER_LABEL from its env,
    # so it finds THAT channel's daily thread. results carry the channel for the
    # summary; a slug that fails in ANY channel counts as failed (for the retry).
    results: list[tuple[str, str, str, bool, str]] = []  # (chan, slug, label, ok, note)
    # Destinations we couldn't reach at all (membership/archived) — named in the
    # manifest note so the alert says "invite the bot", not "4 metrics failed".
    blocked_channels: list = []
    overall_start = time.monotonic()
    prewarm = None
    if not args.no_prewarm and any(
            m["slug"] == "tableau_shot" for d in destinations for m in d["metrics"]):
        from automations.office_metrics import metrics_shot as _shot
        if args.cold_test:
            _shot.SHOT_CACHE = Path(base_env["METRICS_SHOT_CACHE"])
        if args.cold_test or (mode == "live" and _shot.PREWARM_LIVE):
            prewarm = _shot.start_prewarm(o.owner, env=base_env)
            if prewarm:
                print("  📸 taking today's pictures in the background while the "
                      "data downloads", flush=True)
    for dest in destinations:
        chan = dest["channel_id"]
        hdr = dest["header_label"] or ""
        child_env = dict(base_env, METRICS_CHANNEL_ID=chan)
        if hdr:
            child_env["METRICS_HEADER_LABEL"] = hdr
        else:
            child_env.pop("METRICS_HEADER_LABEL", None)

        # PREFLIGHT: can we even reach this channel? If not, record every metric
        # for THIS destination as failed with the real reason and move on to the
        # next channel — instead of pulling Tableau once per metric only to die at
        # the post. Other destinations are untouched, the run still exits 0 (soft
        # INCOMPLETE + alert, unchanged), and the note names the fix.
        if mode == "live" and not o.emails_only:
            blocked = _channel_block_reason(client, chan)
            if blocked:
                print(f"\n⚠ [{dest['channel_name']} ({chan})] SKIPPED — {blocked}\n"
                      f"   {len(dest['metrics'])} metric(s) not posted; no Tableau "
                      f"pull attempted. Re-run this office once the channel is "
                      f"reachable.", flush=True)
                blocked_channels.append((dest["channel_name"], chan, blocked))
                for m in dest["metrics"]:
                    results.append((dest["channel_name"], m["slug"], m["label"],
                                    False,
                                    f"{CHANNEL_UNREACHABLE_PREFIX}{blocked}"))
                continue

        if mode == "live" and o.emails_only:
            # No thread to ensure — but the header is still built and CAPTURED,
            # because it is the day's promise of which boards are coming and the
            # email prints it as its intro. ensure_metrics_thread routes itself
            # into the capture when METRICS_EMAIL_DIR is set.
            from automations.shared import slack_metrics_post as _smp_e
            try:
                _smp_e.ensure_metrics_thread(
                    sections=[m["label"] for m in dest["metrics"]])
            except Exception as e:              # noqa: BLE001
                print(f"  ⚠ could not record the board list for the email: {e}")
        elif mode == "live":
            # slack_metrics_post read CHANNEL_ID + HEADER_LABEL at import — rebind
            # both so the header thread + replies land in THIS destination's channel
            # (and under its labelled thread when a channel is shared).
            smp.CHANNEL_ID = chan
            smp.HEADER_LABEL = hdr
            # METRICS_FORCE_HEADER=1: an --only run that is the day's FIRST post
            # (a recovery posting the quick boards before the slow ones) must
            # still open the thread -- otherwise every board fails on "couldn't
            # find today's header" (2026-10-21). ensure_metrics_thread is
            # idempotent, so an existing header is just reused.
            # The knock boards open their own thread, so a channel (or an --only
            # run) that gets nothing else needs no Metrics header.
            _in_metrics = [m for m in dest["metrics"]
                           if m["slug"] not in KNOCKS_SLUGS]
            if _in_metrics and (
                    not args.only
                    or os.environ.get("METRICS_FORCE_HEADER") == "1"):
                os.environ["METRICS_CHANNEL_ID"] = chan
                if hdr:
                    os.environ["METRICS_HEADER_LABEL"] = hdr
                else:
                    os.environ.pop("METRICS_HEADER_LABEL", None)
                try:
                    # NDS offices post a DIFFERENT board set, so the header must
                    # list THEIR boards, not the internet template's 12. Non-NDS
                    # => sections=None => default 12 (byte-identical).
                    _sections = ([m["label"] for m in _in_metrics]
                                 if o.nds else None)
                    if getattr(args, "thread_ts", None):
                        smp.remember_header_ts(chan, dt.date.today(), args.thread_ts)
                    res = smp.ensure_metrics_thread(sections=_sections)
                    print(f"  [{dest['channel_name']}] header thread: "
                          f"{'existed' if res.get('existed') else 'posted'} "
                          f"({res.get('thread_ts')})")
                    # Hand the ts to every board so none has to read history
                    # to find it (see smp.known_header_ts).
                    if res.get("thread_ts"):
                        child_env["METRICS_THREAD_TS"] = res["thread_ts"]
                except Exception as e:          # noqa: BLE001
                    print(f"  ⚠ [{dest['channel_name']}] could not ensure header "
                          f"thread: {e}")

        if len(destinations) > 1:
            print(f"\n--- {dest['channel_name']} ({chan}) — "
                  f"{len(dest['metrics'])} metric(s) ---")
        for m in dest["metrics"]:
            cmd = _metric_cmd(m, live=(mode == "live"))
            m_env = dict(child_env, **m.get("env", {}))
            ok, note = _run_one(m["label"], cmd, m_env)
            # In-run self-heal: a metric flagged retryable (knocks_gaps — its
            # ownerville scrape intermittently times out and drops BOTH its
            # metrics) gets one or more FRESH-subprocess re-attempts (new
            # ownerville session) before the thread is finalized, so a first-pass
            # flake doesn't sit until a human notices and triggers a rerun. Retry
            # is safe because knocks_run only exits non-zero when the pull raises
            # (pre-post) — see metrics_for.
            retries = m.get("retry_on_fail", 0)
            attempt = 0
            while not ok and attempt < retries:
                attempt += 1
                print(f"\n↻ in-run retry {attempt}/{retries} for {m['label']} "
                      f"(previous attempt: {note})", flush=True)
                ok, note = _run_one(m["label"], cmd, m_env)
                if ok:
                    note = f"{note} (recovered on retry {attempt})"
            results.append((dest["channel_name"], m["slug"], m["label"], ok, note))

    # ---- Did the copy land? One read per mirror channel, after every board is
    # posted. A gap is recorded against the MIRROR channel so the summary, the
    # Hub row and the alert all say which channel is short and which boards it
    # is missing — the run cannot be green for a channel that didn't get them.
    # An unreachable COPY channel is the same story as an unreachable
    # destination — one line naming the channel plus the invite that fixes it,
    # not a list of metric names that were never the problem (the Drew lesson in
    # _collapse_blocked_failures).
    for _mname, _mid, _why in blocked_mirrors:
        results.append((_mname, MIRROR_SLUG, f"{MIRROR_LABEL}{_mname}", False,
                        f"{CHANNEL_UNREACHABLE_PREFIX}{_why}"))
        blocked_channels.append((_mname, _mid, _why))
    if mode == "live" and mirror_ids and not o.emails_only:
        try:
            for _dst, _missing in _mirror_gaps(client, target_chan, mirror_ids,
                                               dt.date.today()):
                _dname = next((n for x, n in zip(_off.extra_channel_ids(o.key),
                                                 _off.extra_channel_names(o.key))
                               if x == _dst), _dst)
                _note = f"copy missing {len(_missing)} post(s): " + \
                        "; ".join(_missing)[:300]
                print(f"\n  ⚠ {_dname} is short — {_note}", flush=True)
                results.append((_dname, MIRROR_SLUG,
                                f"{MIRROR_LABEL}{_dname}", False, _note))
        except Exception as e:                  # noqa: BLE001
            # Unverifiable is not the same as failed — say so and leave the
            # metrics' own verdicts alone [[feedback_dont_explain_away_a_zero]].
            print(f"\n  ⚠ couldn't verify the copy in "
                  f"{', '.join(_off.extra_channel_names(o.key))}: "
                  f"{type(e).__name__}: {str(e)[:140]}", flush=True)

    total = time.monotonic() - overall_start
    if args.cold_test:
        print(f"\n⏱ cold test: boards done in {total:.0f}s", flush=True)
        if prewarm:
            try:
                prewarm.wait(timeout=PER_METRIC_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                prewarm.terminate()
            print(f"⏱ cold test: all pictures done in "
                  f"{time.monotonic() - overall_start:.0f}s", flush=True)
            print((_shot._cache_dir() / "prewarm.log").read_text()[-3000:], flush=True)
    # A board an --only re-run added after the header went up joins the
    # header's list (Megan 2026-12-17). NDS headers list the office's own
    # boards; the others use the fixed D2D list, which already names them.
    if mode == "live" and args.only and o.nds and any(ok for *_x, ok, _ in results):
        from automations.office_metrics import header_sync as _hs
        _hs.sync_office(destinations, [m["label"] for m in metrics
                                       if m["slug"] not in KNOCKS_SLUGS],
                        log=lambda x: print(x, flush=True),
                        expect=[lab for _c, slug, lab, ok, _n in results
                                if ok and slug not in KNOCKS_SLUGS])
    # ---- DELIVER. Everything above rendered boards; for an email office
    # nothing has reached the owner yet, so this is the step that makes the day
    # real. It runs even when some metrics missed: an owner is better served by
    # the eight boards that worked plus a visible line for the two that didn't
    # than by silence [[feedback_fill_but_flag]]. It does NOT run when nothing
    # rendered at all — send_for_office refuses a blank day
    # [[feedback_never_post_blank]].
    email_note = ""
    # A scoped re-run (--only) where every metric failed again rendered NOTHING
    # new: the owner already has this morning's email, and re-sending it is the
    # same boards again (Lala got the same 14-board email 3x on 2026-10-10 from
    # two `--only abp` retries that both failed).
    _rerun_added_nothing = bool(args.only) and not any(
        ok for *_x, ok, _ in results)
    if _rerun_added_nothing and o.emails_only and mode == "live":
        print("\n  ✉️  not re-sent — this re-run added no new board "
              "(the owner already has today's email)", flush=True)
    elif o.emails_only and mode == "live":
        from automations.office_metrics import email_digest as _digest
        try:
            _res = _digest.send_for_office(o, to=review_to or None)
        except Exception as e:                  # noqa: BLE001
            _res = {"ok": False, "reason": f"{type(e).__name__}: {e}"}
        if not review_to:
            _digest.tell_eve(o, _res)
        if _res.get("ok"):
            # A review copy must never read as the office's day being delivered
            # — the owner got nothing [[feedback_green_means_delivered]].
            email_note = (
                (f"REVIEW COPY emailed to {', '.join(review_to)} "
                 f"({_res.get('boards', 0)} board(s)) — {', '.join(o.email_to)} "
                 f"was NOT mailed")
                if review_to else
                (f"emailed to {', '.join(o.email_to)} "
                 f"({_res.get('boards', 0)} board(s))"))
            print(f"\n  ✉️  {email_note}")
        else:
            # The boards exist on disk; only the send failed. Say that, because
            # "re-run the whole office" and "re-send what already rendered" are
            # very different amounts of work — the second is the command below.
            email_note = ("EMAIL NOT SENT — " + str(_res.get("reason", "unknown"))
                          + f"; re-send with: python -m "
                            f"automations.office_metrics.email_digest "
                            f"--office {o.key} --live")
            print(f"\n  ❌ {email_note}")
            # Nothing reached the owner, so the run is NOT green, whatever the
            # metrics did [[feedback_green_means_delivered]].
            results.append((dest_name_email(o), "email_digest",
                            "✉️ Email delivery", False, email_note))

    n_ok = sum(1 for *_x, ok, _ in results if ok)
    print(f"\n{'='*70}\n=== {o.label} metrics summary "
          f"({n_ok}/{len(results)} ok, {total/60:.0f}m, {mode}) ===")
    for chan_name, _slug, label, ok, note in results:
        _pfx = f"[{chan_name}] " if len(destinations) > 1 else ""
        print(f"  {'✅' if ok else '❌'}  {_pfx}{label}  ({note})")
    # A slug is FAILED if it missed in any channel; retry re-posts it to its
    # channel(s). Dedup so a metric posted to 2 channels lists once.
    failed_slugs = list(dict.fromkeys(
        slug for _c, slug, _l, ok, _ in results if not ok))
    failed_labels = list(dict.fromkeys(
        label for _c, _s, label, ok, _ in results if not ok))
    ok_labels = list(dict.fromkeys(
        label for _c, _s, label, ok, _ in results
        if ok and label not in set(l for _c2, _s2, l, o2, _n2 in results if not o2)))

    # The manifest note is what the Hub row and the alert print. A review copy
    # has to say so there too, or today reads as delivered to an owner who got
    # nothing [[feedback_green_means_delivered]].
    _dest_desc = (("REVIEW COPY to " + ", ".join(review_to)
                   + f" (NOT {', '.join(o.email_to)})") if review_to else
                  ("email: " + ", ".join(o.email_to)) if o.emails_only else
                  (f"{len(destinations)} channels" if len(destinations) > 1
                   else _office_channels_label(o)))
    # A blocked channel is THE headline: without it the note reads "0/4
    # metrics posted; failed: churn, rep_activations, order_log, cancels",
    # which sends whoever reads the alert hunting four Tableau views for a
    # problem that is one Slack invite.
    _blocked_note = "; ".join(
        f"CHANNEL UNREACHABLE — {cname} ({cid}): {why}"
        for cname, cid, why in blocked_channels)

    # Manifest for the orchestrator's completeness verify. A FULL live run writes
    # the office's whole verdict; an `--only` re-run MERGES its own metrics into
    # today's (see _merge_only_rerun — the auto-retry has to be able to clear the
    # very flag it is retrying).
    # `succeeded` lets the Hub pill show ORANGE (partial) instead of green when
    # some metrics land and some miss.
    if mode == "live" and args.only:
        if not _merge_only_rerun(o, results, _full, blocked_channels,
                                 dest_desc=_dest_desc,
                                 blocked_note=_blocked_note):
            print("\n  (nothing from today to merge into — partial run, office "
                  "verdict left untouched)", flush=True)
    elif mode == "live":
        from automations.shared import run_manifest as _rm
        # Retry ONLY the metrics that missed — any number of them. A bare
        # ["--live"] here would re-run the whole office and re-post every metric
        # that already landed (no dedup on posting), which is exactly what the
        # orchestrator's auto-retry would then execute unattended.
        #
        # SELF-CONTAINED: must carry --office. The orchestrator's auto-retry
        # passes retry_args INSTEAD OF base_args (which is where --office
        # normally lives), so omitting it here made the retry run with no office
        # and die on "--office is required" (Megan 2026-07-16).
        retry = ["--office", o.key, "--live"]
        # 'email_digest' is a DELIVERY step, not a metric — `--only email_digest`
        # would match no metric and the retry would pull nothing and send
        # nothing. When the boards rendered and only the send failed, the retry
        # is the re-send (seconds, no Tableau); when metrics failed too, the
        # metrics re-run mails the whole set again at the end of it anyway.
        _retry_slugs = [sl for sl in failed_slugs
                        if sl not in ("email_digest", MIRROR_SLUG)]
        if _retry_slugs:
            retry += ["--only", ",".join(_retry_slugs)]
        elif "email_digest" in failed_slugs:
            retry = ["--office", o.key, "--live", "--resend-email"]
        elif MIRROR_SLUG in failed_slugs:
            # A copy that didn't land is the ONLY failure: every board pulled,
            # rendered and posted to the primary channel. An unattended whole-
            # office re-run would post the day's thread there a SECOND time to
            # fix a channel that just needs the copies. So: no auto-retry (empty
            # retry_args → run_manifest.retry_spec returns None), but the office
            # still reads NOT ok, so the Hub row and the alert both show it.
            retry = []
        # …and the same rule applies to the FAILED LIST, which is what the
        # section-drop alert actually prints. One line per blocked channel, not
        # one per metric that never got the chance to run.
        _display_failed, _remediation = _collapse_blocked_failures(
            results, blocked_channels)
        _rm.write_manifest(
            o.report_id, failed=_display_failed, succeeded=ok_labels,
            retry_args=retry, kind="metric", remediation=_remediation,
            note=(f"{n_ok}/{len(results)} metrics posted to {_dest_desc}"
                  + (f"; failed: {', '.join(failed_slugs)}" if failed_slugs else "")
                  + (f"; {_blocked_note}" if _blocked_note else "")))
        # Feed the ONE Hub card's per-office ✅/❌ checklist. Only a FULL live run
        # speaks for the whole office (an --only re-run covers a single metric,
        # so it must not overwrite the office's row with a partial verdict).
        _record_office_status(
            o, ok=not failed_slugs,
            error=("; ".join(_display_failed) if _display_failed else ""))

    if blocked_channels:
        for cname, cid, why in blocked_channels:
            print(f"\n⚠ {cname} ({cid}) was UNREACHABLE — {why}")
    if failed_slugs:
        print(f"\n{len(failed_slugs)} metric(s) didn't post — run COMPLETE with a "
              f"note. Re-run just those: --only <slug>. Missing: {failed_labels}")
    else:
        print("\nAll wired metrics ok ✓")
    print("=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
