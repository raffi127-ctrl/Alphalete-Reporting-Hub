"""Every Hub report card — THE file to edit when adding or changing a report.

Split out of dashboard.py 2026-08-20 (Megan): with several Claude sessions
working concurrently, the 13k-line dashboard was the one file everyone had to
touch — constant collisions. Card work now happens here; dashboard.py
(layout / nav / card schema — Megan-owned) imports AUTOMATED_REPORTS,
WEEKDAY_NAMES and _last_completed_we_sunday from here. The uploaded/shared-
library merge still happens in dashboard.py after the import.

House rules that apply to every card in this file: no hardcoded rows/columns,
preview new multi-tab fills on Marcellus first, every report wires
ti.alert_terminated, cross-platform (macOS AND Windows).
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent

from automations.recruiting_report import fill as _fill  # noqa: E402

SHEET_URL = f"https://docs.google.com/spreadsheets/d/{_fill.SPREADSHEET_ID}/edit"
# Daily Focus reports (Raf + Carlos captainships) live in their own shared
# sheet — one tab per captainship.
DAILY_FOCUS_SHEET_URL = "https://docs.google.com/spreadsheets/d/11FRYGG1hvuxcbWiYtDv7LzVss6ujZE_SOpqfhrQrVAo/edit"
# Carlos 1on1s - Focus Report (the B2B equivalent of Raf's weekly recruiting
# report). Shared module — set CAPTAINSHIP=Carlos when running.
CARLOS_SHEET_URL = "https://docs.google.com/spreadsheets/d/1KLF8diMJ8pwIQWW9IqN7CL288t1l9VGUKxzBcMl8Of4/edit"
# Alphalete Org 1on1s - Focus Reports — third sheet, reps × campaign tabs
# (NDS / B2B / BOX / Retail / JE / Frontier). Shared module — set
# CAPTAINSHIP=Alphalete-Org when running.
ALPHALETE_ORG_SHEET_URL = "https://docs.google.com/spreadsheets/d/1C6BLttOSZhs_dREySac19XkxnMl-Ab_sYacNSl2l6AQ/edit"

# NDS Program - Focus Report — one tab per owner in the NDS tracker (Rafael
# 2026-09-22), our org's and the ones outside it. Its own workbook, in the same
# Drive folder as the Alphalete Org one.
NDS_PROGRAM_SHEET_ID = "1Vu_J7bcSpreIBcsYuAVEQMusL9-RaOSgB65DiKxrYtI"
NDS_PROGRAM_SHEET_URL = (
    "https://docs.google.com/spreadsheets/d/" + NDS_PROGRAM_SHEET_ID + "/edit"
)


WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _last_completed_we_sunday(today: dt.date | None = None) -> dt.date:
    today = today or dt.date.today()
    return today - dt.timedelta(days=(today.weekday() + 1) % 7)


# DEPRECATED (2026-06-29): recruiting_report.run's --week now means the Sheet WE
# Sunday (it reads AppStream from week-7 internally), so callers pass
# _last_completed_we_sunday() directly. This WE-minus-7 helper is the OLD
# AS-picker convention and is no longer wired anywhere — do NOT use it for a
# --week arg or you'll fill the column one week too early.
def _last_completed_as_picker(today: dt.date | None = None) -> dt.date:
    return _last_completed_we_sunday(today) - dt.timedelta(days=7)


def _office_run_args(base_args, report_id: str):
    """CLICK-time args for one office's re-run button.

    If TODAY's run left metrics missing, re-run ONLY those (the run-manifest's
    scoped retry_args); otherwise run the whole office. Scoping matters because a
    re-run RE-POSTS every metric it executes — there's no already-posted guard —
    so a blind full re-run duplicates a thread that's already complete (Megan
    2026-07-16: "it will only try to pull the missed metrics on a rerun?" — now
    it does).

    Date-guarded: a manifest from an earlier day must never scope the button to
    YESTERDAY's misses. args_fn is evaluated on click, so this reads the manifest
    as it stands at click time, not at render. Best-effort — any hiccup falls
    back to the full run, which is always correct, just noisier."""
    try:
        from automations.shared import run_manifest as _rm
        spec = _rm.retry_spec(report_id)
        if spec and spec.get("retry_args"):
            if str(spec.get("run_ts") or "").startswith(dt.date.today().isoformat()):
                return list(spec["retry_args"])
    except Exception:
        pass
    return list(base_args)


def _latest_times_slot() -> str:
    """The Times of Sales slot a Hub click means -- the most recent one that
    has passed. Imported lazily so the Hub can render this card on a machine
    that has never run the sweep."""
    from automations.alphalete_sales_board import times_of_sales as _tos
    return _tos.latest_slot() or "1:00 PM"


def _office_metrics_card() -> dict:
    """ONE card for every per-office daily-metrics feed (Megan 2026-07-17 — was
    a card per office, and only Rashad + Aya ever had one, so the five offices
    added 7/15-16 had no Hub presence at all).

    The office list is read from office_metrics.offices.OFFICES and the
    per-office "re-run" buttons are GENERATED from it — so adding an office stays
    one row in that registry, with no card to hand-write. Per-office outcomes
    show as a ✅/❌ checklist (post_run.channel_status_file, written by each
    office's run). That checklist is what makes one card safe here: a single red
    light would hide a lone office failing.

    Same shape as _tableau_trackers_card, which consolidated the same way."""
    from automations.office_metrics import offices as _off
    from automations.office_metrics import runner as _omr
    offs = [_off.OFFICES[k] for k in _off.ORDER]
    # (label, channel, module, args) per office button. Raf's local office is
    # FIRST and still runs its own older module — same 11 metrics, but it
    # predates the generic runner (see runner.MAIN_OFFICE_*), so its button
    # launches it exactly as its own card always did. The other 7 are generated
    # from the registry.
    buttons = [(_omr.MAIN_OFFICE_LABEL, _omr.MAIN_OFFICE_CHANNEL,
                _omr.MAIN_OFFICE_MODULE, [], "daily_metrics")]
    buttons += [(o.label, o.channel_name, "automations.office_metrics.runner",
                 ["--office", o.key, "--live"], o.report_id) for o in offs]
    # VERIZON OFFICES ride this card too (Megan 2026-11-07: Nico "should be
    # added to the metrics one", not a card of his own). Their metrics come
    # from Credico's email, not Tableau, so the button runs verizon_office.daily
    # -- which posts once a day, so a second click cannot double the thread.
    buttons += [("Nicolas's Local Office (Verizon)", "#alphalete-gp-sales",
                 "automations.verizon_office.daily",
                 ["--office", "nicolas", "--send"], "verizon_daily_nicolas")]
    # One office per line for the breakdown panel (white-space:pre-wrap).
    office_bullets = "\n".join(f"• {lb} → {ch}" for lb, ch, _m, _a, _r in buttons)
    # De-duped: Hammad + Salik share #elite-prime-sales, so the raw list repeats
    # it. Keep first-seen order.
    _seen: set = set()
    channels = ", ".join(
        ch for _lb, ch, _m, _a, _r in buttons
        if not (ch in _seen or _seen.add(ch)))
    return {
        "id": "office-metrics",
        "name": "D2D Office Daily Metrics",
        "creator": "Megan",
        "emoji": "📈",
        "color": "#8B5CF6",
        "category": "🏢 Other Offices",
        "description": (
            f"The same 12 daily metrics as the main report, run for each of the "
            f"{len(buttons)} offices and posted into that office's own Metrics "
            f"thread: {channels}. Every metric slices a shared org-wide view and "
            "filters to the office's owner, so adding an office is config only — "
            "no new Tableau views. Each office runs + posts independently; use "
            "the per-office buttons to re-run just one. Sundays and Mondays "
            "add the Weekly Knock Dispositions board to the knocks threads."),
        "breakdown": (
            "WHAT IT DOES\n"
            f"For each office below, runs all the daily metrics and posts them "
            "into today's Metrics thread in that office's channel (one header "
            "thread per office per day, created first if it isn't up yet).\n\n"
            f"OFFICES\n{office_bullets}\n\n"
            "DAILY KNOCKS + WEEKLY KNOCKS (its own thread in the same channel, "
            "since Raf's Loom of 2026-12-13)\n"
            "• 📋 Weekly Knocks — Tuesday to Saturday the week so far (Monday "
            "through yesterday, averages over those days); Sunday and Monday "
            "the finished week.\n"
            "• 🚪 Total Knocks (one combined board — knocks + time gaps). A "
            "wireless office gets TeleMapper Knocks instead: its reps don't "
            "disposition, so Ownerville records knock times and gaps, not "
            "knock counts. Also one board.\n\n"
            "METRICS POSTED (in thread order)\n"
            "• 📋 Order Log\n"
            "• 📅 Sales Scheduled 6+ Days Out\n"
            "• 🚫 Canceled Orders\n"
            "• 🔁 Ongoing Cancel\n"
            "• ❎ Disconnected New Internets\n"
            "• 🌐 New Internet Churn\n"
            "• 📊 Wireless Churn\n"
            "• 🆕 Rep Activations\n"
            "• 💳 New Internet ABP %\n"
            "• 📸 Tableau Metrics (screenshot of the ATT TRACKER Metrics view, scoped to the office)\n\n"
            "VERIZON OFFICES (Credico's emailed Sales Verification, not Tableau)\n"
            "Rep Activations (4 weeks), Pending Orders, Activation Rate by Rep, "
            "Activation Rate by Week-Ending, Churn Rates by Rep, Order Log "
            "(Excel, pay two weeks behind), Canceled Orders, Disconnected "
            "Orders, + Compliance on Wednesdays, into the day's Verizon Metrics "
            "thread ~11:15 CT (Lucy 4).\n\n"
            "SUNDAYS + MONDAYS (extra board, same thread)\n"
            "• 📋 Weekly Knock Dispositions — per-rep Mon–Sat talk-to "
            "productivity + total apps (Raf's ask, 2026-08-22): talk-to "
            "totals/averages, apps from the Product Sales Summary, first/last "
            "knock, gap time, office totals. BROKEN UP BY TEAM (Raf, "
            "2026-09-13): the reps sit under their team's own totals band, "
            "read off the Team column of the office's sales board — an "
            "office without one keeps the flat board. Runs as its own "
            "scheduler entry "
            "(weekly_knock_dispositions) but reports onto THIS card — no card "
            "of its own. Every office enrolled for Knocks/Time Gaps gets it "
            "(weekly_knock_dispositions/offices.py INCLUDE_ENROLLED=True "
            "since 2026-08-22). Monday posts the SAME week's board again, "
            "into Monday's thread (Raf, 2026-11-16): Monday's daily Total "
            "Knocks board covers Sunday, which nobody knocks, so it would "
            "otherwise be the one thread with no knock content.\n\n"
            "WHEN IT RUNS\n"
            "Daily in the 4am batch, each office in turn."),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "4:50 AM",
            # ~6 min of metrics per office, plus the one-login Tableau capture
            # pass the first office pays for everyone (12th metric, 2026-07-16).
            "estimated_minutes": 6 * len(buttons) + 12,
        },
        "checklist": [],
        "post_run": {
            "message_success": (
                f"✅ Office metrics posted — all 12 metrics in each of the "
                f"{len(buttons)} offices' threads."),
            "message_failed": (
                "❌ An office had a miss — check the per-office checklist, then "
                "re-run that office from its button below."),
            # Drives the ✅/❌ per-office checklist on the card (_channel_status).
            "channel_status_file": "output/office_metrics/_posted_today.json",
        },
        "actions": [
            {
                "label": "Run All Offices",
                "icon": "▶",
                "primary": True,
                "help": (f"Runs all 12 metrics for each of the {len(buttons)} "
                         "offices in turn and posts to each office's own "
                         "channel. Continues past an office that fails. Needs a "
                         "warm Tableau + ownerville session (best run on the "
                         "mini)."),
                "module": "automations.office_metrics.runner",
                "args_fn": lambda: ["--all", "--live"],
            },
        ] + [
            {
                "label": f"Re-run {lb} ({ch})",
                "icon": "🔁",
                "help": ("Re-runs only the metrics that missed today; runs the "
                         "whole office if nothing missed."),
                "module": mod,
                # default-bind — a bare closure would capture the loop variable
                # and every button would run the LAST office.
                "args_fn": (lambda a=args, rid=rid_: _office_run_args(a, rid)),
            }
            for lb, ch, mod, args, rid_ in buttons
        ],
    }


def _b2b_metrics_card() -> dict:
    """ONE card for the B2B Metrics thread, run per office (Megan 2026-07-20 —
    mirrors _office_metrics_card, and scales the same way: the office list is
    read from b2b_metrics.offices.OFFICES and the per-office re-run buttons are
    GENERATED from it, so adding a B2B office stays one registry row).

    This consolidates what used to be several reports racing into one thread
    (b2b_quality + vantura_churn + …) into a single ordered run per office —
    the same win office_metrics gave the D2D side."""
    from automations.b2b_metrics import offices as _bo
    from automations.b2b_metrics import runner as _bmr
    offs = [_bo.OFFICES[k] for k in _bo.ORDER]
    # An office can mirror its thread into extra channels, so show every channel
    # it posts into (primary first) — otherwise a mirrored office reads as one.
    office_bullets = "\n".join(
        "• {} → {}".format(o.label, ", ".join(o.channel_names)) for o in offs)
    _seen: set = set()
    channels = ", ".join(
        c for o in offs for c in o.channel_names
        if not (c in _seen or _seen.add(c)))
    item_lines = "\n".join(
        "• {} {}".format(i["emoji"], i["title"]) for i in _bmr.ITEMS)
    return {
        "id": "b2b-metrics",
        "name": "B2B Metrics",
        "creator": "Megan",
        "emoji": "📊",
        "color": "#2563EB",
        "category": "🏢 Other Offices",
        "description": (
            "The B2B Metrics thread for each B2B office, posted in order into "
            "that office's channel ({}). Consolidates what used to be several "
            "reports racing into one thread into a single ordered run — adding "
            "an office is config only (one registry row).".format(channels)),
        "breakdown": (
            "WHAT IT DOES\n"
            "For each B2B office below, captures the ordered set of items and "
            "posts them into today's 'B2B Metrics' thread in that office's "
            "channel (one header thread per office per day, created first if it "
            "isn't up yet).\n\n"
            "OFFICES\n{}\n\n"
            "POSTED (in thread order)\n{}\n\n"
            "WHEN IT RUNS\n"
            "In the 4:00am orchestrator flow on Lucy 2."
        ).format(office_bullets, item_lines),
        "assignees": ["Lucy 2"],
        "schedule": {
            "frequency": "daily",
            # `time` must be a real clock value (drives sort + the "Daily at …"
            # label); the descriptive cadence lives in time_label (box-order-log
            # pattern). Was a prose string that rendered literally + broke sort.
            "time": "5:00 AM",
            "time_label": "4am flow (~5 AM CST)",
            "estimated_minutes": 10 * len(offs),
        },
        "checklist": [],
        "post_run": {
            "message_success": (
                "✅ B2B Metrics posted — every item in each office's thread."),
            "message_failed": (
                "❌ A B2B Metrics item missed — check the log and re-run that "
                "office from its button below."),
            # Per-office ✅/❌ rows naming EVERY channel each office posts into
            # (mirrors + fan-out included) — written by runner main()'s loop.
            "channel_status_file": "output/b2b_metrics/_posted_today.json",
        },
        "actions": [
            {
                "label": "Run All Offices",
                "icon": "▶",
                "primary": True,
                "help": ("Captures + posts the ordered B2B Metrics set for each "
                         "office into its channel. Continues past a failed "
                         "item. Needs a warm Tableau session — run on Lucy 2."),
                "module": "automations.b2b_metrics.runner",
                "args_fn": lambda: ["--office", _bo.ORDER[0], "--post"],
            },
        ] + [
            {
                "label": "Re-run {} ({})".format(o.label, o.channel_name),
                "icon": "🔁",
                "help": "Re-captures + posts this office's B2B Metrics thread.",
                "module": "automations.b2b_metrics.runner",
                "args_fn": (lambda k=o.key: ["--office", k, "--post"]),
            }
            for o in offs
        ],
    }


def _tableau_trackers_card() -> dict:
    """ONE card for the country-wide Tableau trackers, posted to EVERY channel
    off a single capture (Megan 2026-07-14 — was 5 cards, one per org).

    The channel list is read from slack_post.ORG_CHANNELS, and the per-channel
    "re-post" buttons are GENERATED from it — so adding a channel is one line in
    that map and the Hub picks it up automatically, with no card to hand-write.
    Per-channel outcomes show as a ✅/❌ checklist (see _tableau_channel_status),
    and the standard manifest-retry button re-posts only the channels that
    missed. That's what makes one card safe here: a single red light would hide
    a lone channel failing.

    B2B Box IS listed on this card's thread but posts LATER on its own run
    (_tableau_box_card) — its Tableau data isn't in during the 4am run, so its
    image follows ~7am. Two runs, two pills, so a board that simply hasn't
    landed yet doesn't turn the 4am card red."""
    from automations.tableau_screenshots import slack_post as _sp
    from automations.tableau_screenshots import pages as _pages
    # Org-wide boards = every channel gets them. EXCLUDE opt_in_only boards: those
    # post ONLY to the channels that name them (ORG_TRACKERS), so counting them as
    # "posted to every channel" would overstate the card. They're covered in the
    # CHANNEL-SPECIFIC section of the breakdown instead.
    morning = [p for p in _pages.PAGES
               if not _pages.is_late(p) and not _pages.is_opt_in_only(p)]
    late = [p for p in _pages.PAGES if _pages.is_late(p)]
    # Every tracker that shows in the thread (org-wide + late), in board order —
    # excludes only opt-in-only boards. Late boards (B2B Box) are LISTED here from
    # the start; their image just follows once the data refreshes. (Megan 7/28)
    _display = [p for p in _pages.PAGES if not _pages.is_opt_in_only(p)]
    # Boards TODAY's run left out because their source wasn't in yet (an email
    # tracker's .xlsx hadn't landed) — read from the status file so the success
    # line reports exactly what posted, not a blanket "all N". Stale/absent → none.
    _omitted_today: list = []
    try:
        _sf = WORKSPACE / "output/tableau_screenshots/_posted_today.json"
        if _sf.exists():
            _d = json.loads(_sf.read_text())
            if _d.get("date") == dt.date.today().isoformat():
                _omitted_today = list(_d.get("omitted") or [])
    except Exception:
        _omitted_today = []
    trackers = "\n".join(
        f"{i}. {p['title']}" + ("  — posts ~7am" if _pages.is_late(p) else "")
        for i, p in enumerate(_display, 1))
    late_names = ", ".join(p["title"] for p in late)
    # Prose form (one line, for the card description sentence).
    channels = ", ".join(_sp.ORG_LABEL[o] for o in _sp.ORGS)
    # Bulleted form (one Slack channel per line, for the breakdown panel — the
    # panel is white-space:pre-wrap, so the newlines survive). An org whose label
    # covers two channels ("#a + #b") is split so each channel gets its own line.
    channel_bullets = "\n".join(
        f"• {name.strip()}"
        for o in _sp.ORGS
        for name in _sp.ORG_LABEL[o].split(" + "))
    return {
        "id": "tableau-screenshots",
        "name": "Tableau Country Trackers",
        "creator": "Megan",
        "emoji": "📸",
        "color": "#1F4E79",
        "category": "📊 Metrics",
        "description": (
            f"Posts {len(_display)} Tableau country sales trackers as images "
            "daily into a 'Tableau Country Trackers M/D/YYYY' thread in every "
            f"sales channel: {channels}. The boards are country-wide, so all "
            "channels get identical images from a single capture (one Tableau "
            f"login) in the 4am run. Replaces Jolie's manual tracker post. "
            f"{late_names} is listed in the thread from the start; its image "
            "follows once its data refreshes (~7am)."),
        "breakdown": (
            "WHAT IT DOES\n"
            f"Grabs these {len(_display)} Tableau country trackers as images and "
            "posts them into today's dated thread in every channel below (the "
            f"first {len(morning)} in the 4am run; {late_names} follows ~7am).\n\n"
            f"TRACKERS\n{trackers}\n\n"
            f"CHANNELS\n{channel_bullets}\n\n"
            "B2B BOX (POSTS ~7AM)\n"
            f"{late_names}'s numbers don't settle until its Tableau data "
            "refreshes (~7am) — that tracker is posted then.\n\n"
            "IF A CHANNEL MISSES\n"
            "The card shows a per-channel checklist after the run. Use "
            "'Retry failed only' to re-post just the channels that missed, or "
            "the per-channel buttons under More actions."),
        "assignees": ["Lucy 3"],  # runner since 2026-08-22 (schedule_config machine field is the source of truth)
        "schedule": {
            "frequency": "daily",
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 12,
        },
        "checklist": [],
        "post_run": {
            "message_success": (
                (f"✅ Tableau Country Trackers posted — all {len(morning)} tracker "
                 f"screenshots in the dated thread in every channel. "
                 f"({late_names} follows on its own card once its data lands.)")
                if not _omitted_today else
                (f"✅ Tableau Country Trackers posted — "
                 f"{len(morning) - len(_omitted_today)} of {len(morning)} boards in "
                 f"the dated thread in every channel. Not posted this run "
                 f"(source not in yet): {', '.join(_omitted_today)} — reposts "
                 f"automatically once it lands. "
                 f"({late_names} follows on its own card once its data lands.)")),
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
            # Drives the ✅/❌ per-channel checklist on the card (_channel_status).
            "channel_status_file": "output/tableau_screenshots/_posted_today.json",
        },
        "actions": [
            {
                "label": "Post Today's Trackers (all channels)",
                "icon": "▶",
                "primary": True,
                "help": (f"Captures the {len(morning)} Tableau trackers once and "
                         f"posts them to every channel. Needs a warm Tableau "
                         f"session (best run on the mini). {late_names} is not "
                         f"included — use its own card."),
                "module": "automations.tableau_screenshots.run",
                "args_fn": lambda: [],
            },
        ] + [
            {
                # No help text — the label says it. It's just a full re-run of
                # that one channel (Megan 2026-07-14).
                "label": f"Re-post {_sp.ORG_LABEL[o]}",
                "icon": "🔁",
                "module": "automations.tableau_screenshots.run",
                # default-bind o — a bare closure would capture the loop variable
                # and every button would post to the LAST org.
                "args_fn": (lambda org=o: ["--orgs", org, "--replace"]),
            }
            for o in _sp.ORGS
        ],
    }


def _tableau_box_card() -> dict:
    """The late half of the tracker set: B2B Box, posted once its data is in.

    Same code, same channels, same thread as _tableau_trackers_card — only the
    timing differs, so everything here is derived from the same pages.py/
    ORG_CHANNELS source rather than restated. Its own card because it's its own
    run with its own outcome: Box failing at 7am and the 5:00 batch failing are
    different problems, and one pill couldn't tell Megan which happened."""
    from automations.tableau_screenshots import slack_post as _sp
    from automations.tableau_screenshots import pages as _pages
    late = [p for p in _pages.PAGES if _pages.is_late(p)]
    late_names = ", ".join(p["title"] for p in late)
    channels = ", ".join(_sp.ORG_LABEL[o] for o in _sp.ORGS)
    channel_bullets = "\n".join(
        f"• {name.strip()}"
        for o in _sp.ORGS
        for name in _sp.ORG_LABEL[o].split(" + "))
    return {
        "id": "tableau-screenshots-box",
        "name": "Tableau Country Trackers — Box (late)",
        "creator": "Megan",
        "emoji": "📦",
        "color": "#1F4E79",
        "category": "📊 Metrics",
        "description": (
            f"Adds the {late_names} image to the morning's "
            "'Tableau Country Trackers M/D/YYYY' thread in every sales channel "
            f"({channels}) — but only once Box's Tableau data has actually "
            "refreshed. Box's numbers don't settle until ~7am, so it used to "
            "post yesterday's figures with the 5:00 batch."),
        "breakdown": (
            "WHAT IT DOES\n"
            f"Captures {late_names} and adds it to the tracker thread that "
            "already went out at 5:00 — same thread, every channel below. The "
            "thread's header lists Box from 5:00, marked as still coming; this "
            "run posts the image and clears that note.\n\n"
            "WHEN IT RUNS\n"
            "Not on a clock. It waits for Box's Tableau data to actually land "
            "and posts within ~12 minutes of that — usually before 7am, and by "
            "8am at the latest even if the check can't confirm (it posts "
            "anyway rather than skip). It's the same readiness check the Org "
            "Sales Board already waits on.\n\n"
            f"CHANNELS\n{channel_bullets}\n\n"
            "IF A CHANNEL MISSES\n"
            "Per-channel checklist, same as the main tracker card. Re-running "
            "is safe — a channel that already has today's Box image is left "
            "alone."),
        "assignees": ["Lucy 3"],  # runner since 2026-08-22 (schedule_config machine field is the source of truth)
        "schedule": {
            "frequency": "daily",
            "time": "7:00 AM",
            "estimated_minutes": 3,
        },
        "checklist": [],
        "post_run": {
            "message_success": (
                f"✅ {late_names} posted into today's tracker thread in every "
                "channel."),
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
            "channel_status_file": "output/tableau_screenshots/_posted_today_box.json",
        },
        "actions": [
            {
                "label": "Post Box Now (all channels)",
                "icon": "▶",
                "primary": True,
                "help": ("Captures Box and adds it to today's tracker thread in "
                         "every channel. Only do this if Box's data is in — "
                         "before ~7am it's still yesterday's numbers. Safe to "
                         "re-run; channels that already have it are skipped."),
                "module": "automations.tableau_screenshots.run",
                "args_fn": lambda: ["--late-only"],
            },
        ] + [
            {
                "label": f"Re-post Box to {_sp.ORG_LABEL[o]}",
                "icon": "🔁",
                "module": "automations.tableau_screenshots.run",
                # default-bind o — a bare closure would capture the loop variable
                # and every button would post to the LAST org.
                "args_fn": (lambda org=o: ["--late-only", "--orgs", org,
                                           "--replace"]),
            }
            for o in _sp.ORGS
        ],
    }
# --------------------------------------------------------------------------
# LUCY ECO RELAY -- the enrolled-office roster AND each office's own posting
# schedule. Hours and timezone come from the registry the poster iterates
# (automations.icd_alerts.offices); the CADENCE does not live in code at all --
# each owner picks it during setup and it is stored on the relay workbook, so
# it has to be read from there.
#
# READ FROM A CACHE FILE, NEVER FROM SHEETS. This is import-time code in the
# Hub, and a Sheets round trip here hung the whole app on a cold auth. The
# cache is refreshed by automations.icd_alerts.schedule_cache.
# --------------------------------------------------------------------------
_ICD_SCHED_CACHE = Path("output") / ".icd_relay_schedule.json"


# The abbreviation, not the city: an owner in Tyler does not live in Chicago.
# Short rather than "Central Standard Time" because this sits in a table.
_ICD_TZ_SHORT = {"America/Chicago": "CST", "America/New_York": "EST",
                 "America/Denver": "MST", "America/Los_Angeles": "PST"}


def _icd_tz_short(zone: str) -> str:
    return _ICD_TZ_SHORT.get(zone) or str(zone).split("/")[-1].replace("_", " ")


def _icd_hm12(text: str) -> str:
    """'13:30' -> '1:30 PM'. Built by hand, not strftime: %-I is glibc-only and
    every report here has to run on Windows too."""
    try:
        h, m = [int(x) for x in str(text).split(":")[:2]]
    except Exception:  # noqa: BLE001
        return str(text)
    ampm = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    return "%d:%02d %s" % (h12, m, ampm)


def _icd_cadence_label(minutes) -> str:
    try:
        n = int(minutes or 0)
    except Exception:  # noqa: BLE001
        return "on its own schedule"
    if n == 0:
        # cadence_min 0 is the FIXED-SLOT choice, not "never" [[knocks_post]].
        return "at 2:00 PM · 5:15 PM · 9:00 PM"
    if n == 60:
        return "once an hour"
    return "every %d minutes" % n


def _icd_text_cadence_label(minutes, knocks) -> str:
    """Same as _icd_cadence_label, except 0 does NOT mean the fixed slots here.

    A TEXT FOLLOWS THE BOARD IT IS A COPY OF. The sign-up form never asks a
    cadence for a group chat -- it is the same board, "as well as" Slack -- so
    these arrive as 0 and knocks_post fills in the office's own board cadence
    (`beat`). Only when the office has no interval board either does 0 keep its
    fixed-slot meaning. Printing "at 2:00 PM · 5:15 PM · 9:00 PM" for all of
    them would have told Carlos and Colten their texts run on set times when
    they ride a 30-minute board -- see knocks_post's note on the 2026-09-15
    14:05 send.
    """
    try:
        n = int(minutes or 0)
    except Exception:  # noqa: BLE001
        return "on its own schedule"
    if n > 0:
        return _icd_cadence_label(n)
    beat = 0
    for _name, cad in (knocks or []):
        try:
            cad = int(cad or 0)
        except Exception:  # noqa: BLE001
            continue
        if cad > 0:
            beat = cad
            break
    if beat:
        return "with their board, %s" % _icd_cadence_label(beat)
    return _icd_cadence_label(0)


def _icd_schedule_by_office() -> dict:
    """{office_key: {'alerts': [names], 'knocks': [[name, cadence_min]]}}.

    CACHE-ONLY, AND DELIBERATELY SO. This runs at Hub import. A Sheets round
    trip here hung the Hub for minutes on a cold auth when it was first tried
    (2026-09-12) -- every card in the app waiting on one card's detail line.
    The cache is refreshed out of band by

        python -m automations.icd_alerts.schedule_cache --refresh

    and a missing cache costs this card its cadence line, nothing else.
    """
    import json as _json
    try:
        return _json.loads(_ICD_SCHED_CACHE.read_text())
    except Exception:  # noqa: BLE001 — no cache yet is not a failure
        return {}


def _icd_relay_roster() -> str:
    try:
        from automations.icd_alerts import offices as _icd
        rows = _icd.active()
    except Exception:  # noqa: BLE001
        return ("**•** Roster unavailable — read the **Office Channels** tab "
                "of the *Lucy Access App* workbook.")
    if not rows:
        return "**•** No offices enrolled yet."

    sched = _icd_schedule_by_office()
    out = []
    for o in rows:
        s = sched.get(o.key) or {}
        out.append("**• %s — %s**" % (o.owner, o.label))

        alerts = s.get("alerts") or []
        out.append("   ◦ Credit checks & sales → %s, within a few minutes"
                   % (", ".join(alerts) if alerts
                      else "_no channel approved yet_"))

        kn = s.get("knocks") or []
        tx = s.get("texts") or []
        if kn:
            out.append("   ◦ Knock boards → %s"
                       % " · ".join("%s %s" % (name, _icd_cadence_label(cad))
                                    for name, cad in kn))
        elif not tx:
            # ONLY when there is no text room either. An office whose board goes
            # to a group chat and nowhere else read as "none approved yet" here
            # until 2026-09-26, which is the Hub saying a live board does not
            # exist -- Cyrus's was live for days that way.
            out.append("   ◦ Knock boards → _none approved yet_")
        if tx:
            out.append("   ◦ Texted boards → %s"
                       % " · ".join(
                           "%s %s" % (name,
                                      _icd_text_cadence_label(cad, kn))
                           for name, cad in tx))

        sat = ("Sat %s–%s" % (_icd_hm12(o.sat_start), _icd_hm12(o.sat_end))
               if o.saturday else "no Saturday")
        out.append("   ◦ Only posts M–F %s–%s · %s · %s"
                   % (_icd_hm12(o.day_start), _icd_hm12(o.day_end), sat,
                      _icd_tz_short(o.timezone)))
    return "\n".join(out)


def _second_round_post_card() -> dict:
    """ONE card for the 2nd Round Daily Update Post, every office it is on for
    (Megan 2026-10-26: "one hub card ... and then list the offices"). The
    office list and the pass count come from raf_daily_update/offices.py, so
    turning an office on there is the whole card change. Each office's run
    publishes to this card under its own Report Name; phase_runs counts
    DISTINCT names, so the pill goes green only when every office posted."""
    from automations.raf_daily_update import offices as _off
    offs = list(_off.OFFICES.values())

    def _line(o) -> str:
        if getattr(o, "text_group", ""):
            # No leaders' Slack room: a group text (raf_daily_update/text_group.py).
            from automations.raf_daily_update.text_group import local_time
            at = local_time(o) + " his time"
            if o.text_live:
                return (f"• **{o.owner}** (office {o.office_id}) — group text "
                        f"to **{o.text_group}** (leaders only) at {at}: how "
                        f"many accepted, with the picture (names + phones)")
            return (f"• **{o.owner}** (office {o.office_id}) — group text to "
                    f"**{o.text_group}** at {at}; **preview** in Megan's DM "
                    f"until her go")
        what = ("sheet + Slack post" if o.sheet else
                "Slack post only — the sheet is filled by Omar Daily Update")
        where = ("its own recruiting channel" if o.posts_in_own_channel
                 else "#org-indeed-accounts")
        if getattr(o, "post_paused", ""):
            return (f"• **{o.owner}** (office {o.office_id}) — {what}; "
                    f"**post PAUSED** ({o.post_paused}) — nothing goes to "
                    f"{where} until it's turned back on")
        return f"• **{o.owner}** (office {o.office_id}) — {what}; posts in {where}"

    return {
        "id": "2nd-round-daily-update-post",
        "name": "2nd Round Daily Update Post",
        "creator": "Megan & Claude",
        "emoji": "\U0001F91D",
        "color": "#1C3A63",
        "category": "\U0001F3AF Recruiting",
        "self_scheduled": True,
        "description": (
            "End of day, Lucy posts each office's 2nd round outcomes for the "
            "day: who showed, who was BOB'd (with start date), and a tag for "
            "every leader who hired so they text their new start. On for: "
            + ", ".join(o.owner for o in offs) + "."
        ),
        "breakdown": (
            "WHAT IT DOES\n"
            "At **5:00 PM CT, Mon–Sat**, Lucy 2 posts a **Daily Update M/D** "
            "thread per office: the congrats ask, the pre-made text, a picture "
            "of the day's showed rows (NO SHOWs left out), and one line per "
            "leader who hired — tagged, so they text the new start and reply "
            "\u201csent\u201d. A leader Lucy can't tag is named for the office's "
            "helper to tag by hand; that tag is remembered next time. If a "
            "recruiter already posted the day's Daily Update, Lucy only adds "
            "the tags to THEIR thread.\n\n"
            "WHERE THE NUMBERS COME FROM\n"
            "ApplicantStream (Lucy Reports login) → pick the office → Reports → "
            "**Retention Details New** → the day's column → the 2nd Round "
            "roster / Showed / Offered / Brought on Board detail pages. The "
            "BOB-call result (LM, Declined, Letting me know, Leader said no) "
            "and the BOB date come from the **Calendar** row's Follow-Up "
            "dropdown; the start time from the start day's \u201cFirst Day of "
            "Training\u201d row.\n\n"
            "OFFICES IT'S ON FOR\n"
            + "\n".join(_line(o) for o in offs) + "\n"
            "Add an office: one entry in `automations/raf_daily_update/"
            "offices.py` + its line in `deploy/raf_daily_update.sh`.\n\n"
            "SAFETY\n"
            "Posts once a day per office and channel, never a blank board "
            "(nobody showed = no post). Offices run one after the other on "
            "Lucy 2's one AppStream console. A failed office posts its own "
            "alert to **#claudecorrections-and-requests**. The pill is green "
            "only when EVERY office posted. The **Run** button is a DRY RUN "
            "of Raf's — it pulls and draws but posts nothing."
        ),
        "assignees": ["Lucy 2"],
        "run_machine": "Lucy 2",
        # Registry entry WITHOUT --post: the button can never post.
        "run_rerun_id": "raf_daily_update",
        # The 5 PM wrapper's offices only: a text-group office (Cody) runs
        # off Lucy 1's 6:30 PM clock tick and publishes no phase here, so counting it
        # would keep the pill from ever going green.
        "daily_runs": max(1, len([o for o in offs
                                  if not getattr(o, "text_group", "")])),
        "phase_runs": True,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [0, 1, 2, 3, 4, 5],   # Mon–Sat (Mon=0)
            "time": "5:00 PM",
            "time_label": "5:00 PM CT, Mon–Sat",
            "estimated_minutes": 20,
        },
        "checklist": [],
    }


AUTOMATED_REPORTS = [
    # Interviewer Retention -- TEST WEEK (Megan 2026-11-27, "run it for the next
    # week and make sure it matches before taking it live"; "Lucy first"). Its
    # own LaunchAgent (com.alphalete.interviewer-retention-test) on Lucy 3, once
    # a day Mon-Sat after 7 PM CT, NOT the 4am batch. Writes only a TEST COPY.
    # CARD ID MUST SLUG-MATCH parallel.REPORT_ID (`interviewer_retention_test`).
    # Project card: https://claude.ai/artifact/UP4JrLoKyHLDN3H2RtRHfg#interviewer-retention-sheet
    {
        "id": "interviewer-retention-test",
        "name": "Interviewer Retention \u2014 test week (AppStream vs Camila's tracker, Raf)",
        "category": "\U0001F3AF Recruiting",
        "creator": "Megan & Claude",
        "emoji": "\U0001F9EA",
        "color": "#6A1B9A",          # the ARS tab's Qualified Retention purple
        "assignees": ["Lucy 3"],
        "run_machine": "Lucy 3",
        "run_rerun_id": "interviewer_retention_test",
        "self_scheduled": True,
        "daily_runs": 1,
        "schedule": {
            "frequency": "daily",
            "weekdays": [0, 1, 2, 3, 4, 5],
            "time": "7:00 PM",
            "time_label": "after 7:00 PM CT, Mon\u2013Sat",
            "estimated_minutes": 10,
        },
        "sheet_url": (
            "https://docs.google.com/spreadsheets/d/"
            "1dUUbyM6_cCfuR4y0jRCYEIEgNQNwjcJIC-6t7LzFKDY/edit"
        ),
        "description": (
            "A **test run** of filling Raf's ARS sheet (office 11280) straight "
            "from **ApplicantStream**, instead of the interviewers typing it. "
            "Every evening it fills a **test copy** of his tab and compares it "
            "with what the interviewers logged in **Camila's web tracker**."
            "\n\n"
            "Megan, Camila and Perla get one group DM with the week's numbers side by side, and the "
            "copy's **Differences** tab lists every applicant who doesn't match. "
            "The tracker and the real ARS tab are never touched."
        ),
        "breakdown": (
            "WHAT IT DOES\n"
            "**\u2022** Reads Raf's AppStream calendar for the week so far "
            "(plus 2 weeks back and 7 days ahead): who showed up, the "
            "interviewer (**Done By**), Qualify / Disqualify / Decline, the "
            "invite to the 2nd round, and the 2nd round's result.\n"
            "**\u2022** Fills the three boxes (Qualified, Answered / Booked, 2nd "
            "Round Showed) as plain numbers, week total next to the name, and "
            "each person's row, on the TEST COPY only.\n"
            "**\u2022** Compares with Camila's tracker (ARS Interview Tracker - "
            "data \u2192 Interviews, Raf's rows) and writes the "
            "**Differences** tab, then DMs Megan, Camila and Perla.\n"
            "\n"
            "WHAT TO WATCH\n"
            "**\u2022** A blank **Done By** in AppStream can't be credited to "
            "anyone: it shows on a 'Not marked in AppStream' row.\n"
            "**\u2022** It's a test: it keeps running until it's switched off "
            "(`rerun install_interviewer_retention_test_agent --remove` on Lucy 3)."
        ),
        "post_run": {
            "message_success": "\u2705 Interviewer Retention test \u2014 copy filled and the group DM sent.",
            "message_failed": "\u274c Interviewer Retention test failed \u2014 see the log above.",
        },
    },
    # New Script Tracker (Megan 2026-12-11): Valentina Rusconi starts the new 1st
    # round script; one Lucy post to the 'New 1st Round Script Test' group each evening she interviews. Its own
    # LaunchAgent (com.alphalete.new-script-tracker, Lucy 3), so self_scheduled.
    # CARD ID slug-matches the report_id `new_script_tracker`.
    {
        "id": "new-script-tracker",
        "name": "New Script Tracker \u2014 Valentina's 2nd round show-up",
        "category": "\U0001F3AF Recruiting",
        "creator": "Megan & Claude",
        "emoji": "\U0001F4C8",
        "color": "#2E7D32",
        "assignees": ["Lucy 3"],
        "run_machine": "Lucy 3",
        # Print-only on a hand run: the Run button can never send.
        "run_rerun_id": "new_script_tracker",
        "self_scheduled": True,
        "daily_runs": 1,
        "schedule": {
            "frequency": "daily",
            "weekdays": [0, 1, 2, 3, 4, 5],
            "time": "7:00 PM",
            "time_label": "7:00 PM CT, Mon\u2013Sat",
            "estimated_minutes": 1,
        },
        "description": (
            "Is the **new 1st round script** getting more people to show up "
            "to their 2nd round? Valentina Rusconi started it on **Fri 12/11**; "
            "her first show-up results come in **Mon 12/14**. The goal is "
            "**80%** (she was at **61%** before)."
            "\n\n"
            "Every evening she interviews, Lucy posts in the **New 1st Round "
            "Script Test** Slack group: today's show-up %, "
            "the total since 12/11, whether it went **up or down** from "
            "the day before, and a **chart of the last 7 days**. The live "
            "sheet keeps every day."
        ),
        "breakdown": (
            "WHAT IT COUNTS\n"
            "**\u2022** Only people whose **1st round** she did **on or after "
            "12/11** \u2014 the ones who heard the new script.\n"
            "**\u2022** A 2nd round counts on the day it happens. Showed = "
            "'Showed'; No Show, Cancelled and Reschedule Requested = didn't "
            "show.\n"
            "**\u2022** A 2nd round with no result typed yet is not a no-show: "
            "it's left out and counted the evening it's marked.\n"
            "**\u2022** Source: Camila's ARS web, tab **Interviews**.\n"
            "\n"
            "WHEN IT SENDS\n"
            "**\u2022** **7 PM CT, Mon\u2013Sat**, only on a day she did 1st rounds "
            "or had new-script 2nd rounds. Nothing on a quiet day.\n"
            "\n"
            "TO TRACK SOMEONE ELSE\n"
            "Add them to `automations/new_script_tracker/config.json` (name, "
            "start date, goal)."
        ),
        "sheet_url": (
            "https://docs.google.com/spreadsheets/d/"
            "1UfAohdB7NECRHpI6SOVDO-kPz6HtiRWqDUzyo-F6G1s/edit"
        ),
        "post_run": {
            "message_success": "\u2705 New Script Tracker \u2014 today's numbers printed (the Run button never sends).",
            "message_failed": "\u274c New Script Tracker failed \u2014 see the log above.",
        },
    },
    # 1st to 2nd Below the Mark — the HR alert. Its own LaunchAgent
    # (com.alphalete.below-the-mark) at each office's own 11:00 AM and 6:30 PM
    # (eight CT times, Mon-Sat), NOT the 4am batch, so
    # self_scheduled puts it under the TIME SET reports with its real times.
    # CARD ID MUST SLUG-MATCH the wrapper's report_id (`below_the_mark`), or the
    # resolver files its runs under a library card of its own and this card says
    # "no run logged" forever — see day_orchestrator.test_hub_card_ids.
    {
        "id": "below-the-mark",
        "name": "Recruiting - 1st showed up booked 2nd low numbers report",
        "category": "🎯 Recruiting",
        "creator": "Eve & Claude",
        "emoji": "🚩",
        "color": "#EA4335",          # the alert red the retention column uses
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "below_the_mark",
        "self_scheduled": True,
        # EIGHT passes a day (Rafael 2026-09-21): each time zone at its own
        # 11:00 AM and 6:30 PM. Same fill every time, so the pill counts runs.
        "daily_runs": 8,
        "schedule": {
            "frequency": "daily",
            "weekdays": [0, 1, 2, 3, 4, 5],
            "time": "8:30 PM",
            "time_label": "11 AM · 6:30 PM local, per office (10 AM–8:30 PM CT)",
            "estimated_minutes": 10,
        },
        "sheet_url": (
            "https://docs.google.com/spreadsheets/d/"
            "1l4Q0SreuddKZrgXwb9MytF-EdPZH-H1hLsa69epq-n8/edit"
        ),
        "description": (
            "The offices at or under **40%** on *Retention first showed up "
            "booked second* day by day, worst first, so HR knows who "
            "to look at first. Each office is re-checked at ITS OWN **11:00 "
            "AM** (yesterday's callbacks are in) and **6:30 PM** (the day "
            "closed) local time, Monday to Saturday."
            "\n\n"
            "Every pass DMs a picture of that time zone's offices — the week so "
            "far, and on Mondays the whole week that just ended — to Rafael, "
            "Carlos, Camila, Perla and Evelyn, one shared group DM."
            "\n\n"
            "⚠️ The tab is a **snapshot, not a history**: each pass replaces "
            "the list. An office that was under the bar at 1 PM and booked its "
            "way out by 6:30 is simply gone from the evening copy."
        ),
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Reads the 41 owners and each one's goal off the "
            "**Interviewers Retention (Interviewer)** tab.\n"
            "**•** Pulls the day's **1st interviews showed up**, **1st showed "
            "up booked 2nd** and the retention between them from "
            "**ApplicantStream** → Reports → Retention Details.\n"
            "**•** Pulls the interviewer on duty and the qualified / "
            "disqualified / declined / booked breakdown from that owner's tab "
            "in the six **ARS REPORT** workbooks.\n"
            "**•** Lists only the offices at or under 40%, sorted worst first, "
            "and DMs a screenshot of the result.\n"
            "\n"
            "WHAT TO WATCH\n"
            "**•** The two source tabs label the SAME week **seven days "
            "apart** — the retention tab names the Sunday that STARTS it, the "
            "ARS REPORT files the Sunday that ENDS it. The run prints both.\n"
            "**•** An office with **no interviews that day** is left off "
            "rather than shown at 0%: no reading is not the same as a bad "
            "reading, and it would bury the offices that really are under.\n"
            "**•** The scheduled passes use `--now`, which ignores the A1/B1 "
            "pickers. Without it, a look-back someone left in B1 would freeze "
            "the tab on that old day while it still looked live.\n"
            "**•** The DM must go out from a machine holding **Lucy's** Slack "
            "token. On Eve's Windows box that token is Evelyn's personal "
            "account — and Evelyn is one of the recipients."
        ),
        "post_run": {
            "message_success": "✅ Below the Mark — tab filled and the group DM sent.",
            "message_failed": "❌ Below the Mark failed — see the log above.",
        },
    },
    # Intraday knock boards — its own LaunchAgent (com.alphalete.knocks-intraday)
    # ticking every 5 min, NOT the 4am batch, so self_scheduled puts it under
    # ⏰ TIME SET REPORTS with its real times on the pill (Megan 2026-08-25).
    # CARD ID MUST SLUG-MATCH the wrapper's report_id (`knocks_intraday`), or
    # the resolver files its runs under a library card of its own and this card
    # says "no run logged" forever — see day_orchestrator.test_hub_card_ids.
    {
        "id": "knocks-intraday",
        "name": "Intraday Knock Updates 🚪",
        # Renders under the "Other Offices" divider on the schedule, below the
        # main-office run (Megan 2026-08-25). Every board it posts belongs to a
        # single office's own channel, which is exactly what that section is for.
        "category": "🏢 Other Offices",
        "creator": "Raf & Claude",
        "emoji": "🚪",
        # The knocks amber, same as the board it posts.
        "color": "#B45309",
        # Lucy 3: the rerun/overflow box, on Raf's accounts with
        # ownerville-creds.json already in place, so it impersonates the same
        # offices Lucy 1 does. Picked for load, not access — at 9 PM Lucy 1 is
        # holding the Jiraiya socket listener and has the 11 PM STF Field Check
        # right behind it, while Lucy 3 is idle. The job runs its OWN Chrome
        # profile, so the old one-warm-session-per-account rule doesn't bind
        # (superseded 2026-08-24: ownerville sessions parallelise).
        "assignees": ["Lucy 3"],
        "run_machine": "Lucy 3",
        "run_rerun_id": "knocks_intraday",
        "self_scheduled": True,
        # A PHASE CARD: each slot is its own phase, and the pill advances as
        # each one lands (Megan 2026-08-25: "this should also be a phase card -
        # changing color on each pass"). phase_runs counts DISTINCT Report
        # NAMES, and deploy/knocks_intraday.sh names every publish after the
        # slot that fired ("… — First Knocks (2 PM)" / "— Money Lap (5:15 PM)" /
        # "— End of Day (9 PM)").
        #
        # THREE, NOT FOUR. The 9 PM slot fires as TWO ticks — 21:00 Eastern
        # (=20:00 Central) for aya/hammad/salik/nii, then 21:00 Central for the
        # rest — but that is ONE phase reaching two timezones. Both ticks publish
        # the same name, so they count once. That is also what makes the count
        # immune to a re-run of any single slot, and to the org ever collapsing
        # into one timezone (a plain pass-counter would have needed 4, then 3).
        "daily_runs": 3,
        "phase_runs": True,
        "schedule": {
            "frequency": "daily",
            "time": "9:00 PM",
            "time_label": "2 PM · 5:15 PM · 9 PM office-local",
            "estimated_minutes": 12,
        },
        "description": (
            "Knock boards for the CURRENT day, posted to each office's own "
            "channel at its OWN local 2 PM, 5:15 PM and 9 PM. Every office "
            "gets the 9 PM board; the two afternoon slots are Cody's only. "
            "The morning board still re-pulls the same day from scratch, "
            "because reps keep knocking after 9.\n\n"
            "⏳ **WINDING DOWN.** Offices are moving to the **Daily "
            "Dispositions sign-up**, where each owner picks their own channels "
            "and their own times. An office that enrolls there is dropped from "
            "this roster automatically, so the count below shrinks on its own — "
            "a channel missing from tonight's run has most likely moved, not "
            "broken."
        ),
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Ticks every 5 minutes and asks which offices are owed a "
            "board **right now in their own timezone** — most ticks do nothing "
            "at all and open no browser.\n"
            "**•** A due office gets its **current day** pulled from "
            "Ownerville and posted as the same amber **Total Knocks** board "
            "the morning thread uses, in that office's own channel.\n\n"
            "**•** **Reps who knock under one office but belong to "
            "another** come off that board and get their own. Carlos's "
            "fourteen have been dispositioning on Raf's Ownerville since "
            "2026-09-25, so Raf's board is his reps only and theirs is "
            "drawn from the same pull — same columns, same teal Chan Park "
            "line, their own total. Their board is TEXTED to Carlos's two "
            "iMessage rooms by the **Rep Gap Alerts** job on Lucy 1 (the "
            "box that can send iMessage, and the one already holding Raf's "
            "pull), so this run renders it and sends nothing.\n\n"
            "THE THREE SLOTS (office-local, Mon–Sat)\n"
            "**•** **2:00 PM — First Knocks** and **5:15 PM — Money Lap**: "
            "**Cody's office only** (he asked for these two).\n"
            "**•** **9:00 PM — End of Day**: **every enrolled office**, each "
            "at its own 9 PM. Four offices are Eastern, so the 9 PM run rolls "
            "across the timezones over about an hour rather than firing once.\n"
            "**•** **Minus anyone who enrolled in Daily Dispositions.** The "
            "roster subtracts every Slack channel claimed by a LIVE "
            "dispositions enrollment (read from the same "
            "`onboarded_offices.json` that sign-up writes), so one office "
            "never gets two identical boards seconds apart. An office wired "
            "but still switched OFF keeps getting this one — it is not "
            "sending from there yet.\n"
            "**•** A slot missed by more than 15 minutes is **skipped, not "
            "posted late** — a 2 PM board landing at 6 PM is worse than none.\n\n"
            "WHAT KEEPS IT HONEST\n"
            "**•** **Tonight's pull is never reused tomorrow.** It writes only "
            "to `output/knocks_intraday/`, never the caches the morning board "
            "reads, so the morning re-collects the day and picks up every "
            "knock that landed after 9.\n"
            "**•** Each board is stamped in the office's **own** abbreviation "
            "(CST / EST) — a Michigan board reading 9 PM CST would be an hour "
            "off its own evening.\n"
            "**•** **Never posts blank** — an office that genuinely logged no "
            "knocks is skipped and named in the log, never posted as an empty "
            "board. That is a quiet day, not a fault, and the card stays "
            "green.\n"
            "**•** **A broken pull turns this card RED.** An office whose "
            "scrape raises — a stalled Ownerville table, a dead endpoint — has "
            "no answer at all, so it counts as **failed**, not skipped, and "
            "the corrections channel hears about it. Until 2026-08-30 it "
            "counted as a skip, so a dead board exited clean and the card went "
            "green with an office silently missing its post.\n"
            "**•** One office failing, or one channel refusing an image, does "
            "not stop the others — the rest still post.\n\n"
            "WHO GETS IT\n"
            "**•** Everyone enrolled in **D2D metrics**, so enrolling an "
            "office enrols it here too.\n"
            "**•** **Isaiah is included** — wireless-only, so his board carries "
            "First/Last Knock, Gaps and Total Gaps but no knock counts or "
            "Talk-To columns (Ownerville has no Disposition page for a wireless "
            "office). He was held back until 2026-08-25, when gaps-only rows "
            "started rendering as a real board instead of 'no rows'.\n"
            "**•** **Hammad and Salik post two separate boards** into the "
            "channel they share — deliberate: each owner is measured on his "
            "own reps, so the totals on each are per owner.\n"
            "**•** **Trang** posts with her own FRESH SUCCESS workspace token; "
            "if that file isn't on the machine she's skipped rather than "
            "posted with Lucy's."
        ),
        "post_run": {
            "message_success": "✅ Intraday Knocks — every due office posted.",
            "message_failed": "❌ Intraday Knocks failed — see the log above.",
        },
    },
    # Rep Knock Threads — its own LaunchAgent (com.alphalete.rep-knock-threads,
    # Lucy 3, every 10 min; posts once per clock hour). Card id slug-matches
    # report_id `rep_knock_threads` (deploy/rep_knock_threads.sh publishes it).
    {
        "id": "rep-knock-threads",
        "name": "GPS Red Flags 🚩",
        "category": "📊 Metrics",
        "creator": "Raf & Claude",
        "emoji": "🚩",
        "color": "#B45309",
        "assignees": ["Lucy 3"],
        "run_machine": "Lucy 3",
        # Run button = dry run (renders, posts nothing). A live push is
        # `lucy rerun rep_knock_threads --machine "Lucy 3"`.
        "run_rerun_id": "rep_knock_threads_dry",
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            "time": "9:00 PM",
            "time_label": "Hourly 10 AM – 9 PM CT",
            "estimated_minutes": 4,
        },
        "description": (
            "GPS red flags in **#alphalete-sales-knocking-data**. Any rep whose "
            "**GPS failures today reach 25%** gets a post with just their name, "
            "and their chart goes in the thread — updated hourly. One 🚩 after "
            "the name per day in a row they've been over. The list **resets "
            "every morning**: yesterday's posts are deleted."
        ),
        "breakdown": (
            "WHO GETS POSTED\n"
            "**•** Only reps whose GPS failed on **25%+ of today's doors** "
            "(10+ doors, so 1 out of 3 early doors can't post anyone). Everyone "
            "else gets nothing.\n"
            "**•** The post is the **rep's name + their streak**: 🚩 per worked "
            "day in a row over 25% (a day off doesn't break it). Clean parent; "
            "the chart is inside the thread.\n"
            "**•** **Streaks carry over:** a rep over 25% two worked days "
            "running is posted at the morning reset, before they knock. If "
            "they then knock 10+ doors under 25%, the streak breaks.\n"
            "**•** Once a rep is up for the day, their thread keeps updating "
            "**every hour, 10 AM – 9 PM Central** whenever they log new doors. "
            "New GPS failures add a 🚩 line to the update.\n\n"
            "THE CHART (top to bottom)\n"
            "**•** **Today:** GPS failed %, streak, doors, avg min between "
            "doors, talk-to %, GPS verified %.\n"
            "**•** **Ongoing vitals (Mon–Sun so far):** the same numbers for "
            "the week, every disposition in OwnerVille's colors, and a "
            "day-by-day grid.\n"
            "**•** **Doors this week:** a bold banner per day (red when that "
            "day was over 25%), then every door, newest first — GPS failures "
            "in red (\"0.4 mi away\", \"Location turned off\").\n\n"
            "DAILY RESET\n"
            "**•** The first run each day deletes **Lucy's own** posts from the "
            "day before (charts + names). A rep's or manager's reply in a "
            "thread is never deleted.\n\n"
            "WHERE THE NUMBERS COME FROM\n"
            "**•** OwnerVille → TeleMapper Leads → Today's Activity → Lead "
            "Knocks (**GPS Status** column), Raf's office 11280. Every row is "
            "checked to be 11280 before anything posts.\n"
            "**•** Avg min between doors leaves out gaps over 30 min. Talk-to "
            "= every door except No Answer / Inaccessible."
        ),
        "post_run": {
            "message_success": "✅ Rep Knock Threads — dry run rendered (nothing posted).",
            "message_failed": "❌ Rep Knock Threads failed — see the log above.",
        },
    },
    # 🏢 Other Offices — LUCY ECO RELAY. The ICD-laptop ecosystem: an office
    # reads its OWN SaraPlus and Ownerville with its OWN credentials and relays
    # COUNTS ONLY to the relay workbook; Lucy 3 reads that and does the posting.
    #
    # CARD ID IS LOAD-BEARING. deploy/icd_alerts_poster.sh publishes under
    # report_id `icd_alerts_poster`, which hub_publish maps to `icd-alerts-poster`
    # -- this id. Rename either side and the poster's runs file themselves under
    # a library card of its own and this one reads "no run logged" forever.
    {
        "id": "icd-alerts-poster",
        "name": "Lucy ECOsystem Relay — ICD Offices 🛰️",
        "category": "🏢 Other Offices",
        "creator": "Megan & Claude",
        "emoji": "🛰️",
        # Alphalete red — this is the ICD-facing ecosystem, not an internal report.
        "color": "#B91C1C",
        # LUCY 1 SINCE 2026-09-22 (this said Lucy 3 until 2026-09-27, and the
        # "didn't run today" ticket's paste block sent a reader to check a
        # LaunchAgent on a box that no longer has one). It moved because the
        # poster also TEXTS boards and standings, and texts from Lucy 3 reached
        # some phones and not others; Lucy 1 is the fleet's iMessage box. Lucy 1
        # also HOLDS LUCY REPORTING'S SLACK USER TOKEN -- post.py refuses to
        # --send unless auth_test() returns Lucy Reporting, so a wrong box fails
        # loudly rather than posting every ICD's alerts under Megan's name.
        # Lucy 1 is the original Mac mini, so alerts about it say "the mini".
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        # NO run_rerun_id ON PURPOSE. The only registered action is
        # install_icd_alerts_poster_agent, which reinstalls the LaunchAgent --
        # not a re-run of the report. A button that silently reinstalls when
        # somebody means "post now" is worse than no button.
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            "time": "8:00 AM",
            # Ticks EVERY DAY (StartInterval 60, 8 AM–11 PM). Sunday posts no
            # numbers -- in_field_hours is False for every office -- so the
            # label says Mon–Sat, which is when an owner actually hears from it.
            "time_label": "every minute · 8 AM–11 PM · numbers Mon–Sat",
            "estimated_minutes": 1,
        },
        "description": (
            "Credit-check alerts, sales and knock boards for ICD offices that "
            "are NOT on our Slack workspace tooling — each one running on the "
            "office's own laptop, under the office's own logins.\n\n"
            "**Enrolled right now:**\n" + _icd_relay_roster() + "\n\n"
            "An office enrolls itself from a one-line install and then "
            "*requests* its channels; nothing posts anywhere until a human "
            "approves that request on the **Office Channels** tab."
        ),
        "breakdown": (
            "HOW IT WORKS\n"
            "**•** The ICD's laptop signs in to **their** SaraPlus and "
            "**their** Ownerville, every few minutes, and relays **counts "
            "only** — names and numbers, no credentials — to the *Lucy Access "
            "App* workbook.\n"
            "**•** **No Slack token is ever on an ICD laptop.** Lucy 3 reads "
            "the workbook and does all the posting, which is what keeps the "
            "ecosystem ours to control and to fix remotely.\n"
            "**•** Their SaraPlus and Ownerville passwords never leave their "
            "machine. We cannot read them, and do not want to.\n\n"
            "WHAT EACH OFFICE GETS\n"
            "**•** **Credit checks** — the same 🔍 line the AO room gets, "
            "within a few minutes of the check.\n"
            "**•** **Sales** — the same hype lines, off the same arithmetic as "
            "the AO board.\n"
            "**•** **Knocks & Dispositions boards** on the office's own "
            "cadence (15 / 30 / 60 minutes, or the fixed 2 PM · 5:15 PM · "
            "9 PM slots), inside that office's own field hours.\n"
            "**•** Boards carry **Chan's last week** as a comparison line — "
            "his numbers cannot be pulled live from a relay laptop, so they "
            "come from a cache warmed once a day.\n\n"
            "WHAT KEEPS IT HONEST\n"
            "**•** **Counts only ever go up.** The first relay of a day sets a "
            "baseline, so enrolling mid-afternoon never fires forty alerts for "
            "checks that happened before we were watching.\n"
            "**•** **Nothing posts unapproved.** An office that has requested "
            "channels but not been approved is held, and the waiting request "
            "is announced in the corrections channel.\n"
            "**•** **A quiet laptop is chased, not ignored.** An office that "
            "stops relaying gets its owner DMed every 30 minutes between 11 AM "
            "and 9 PM their time, and the corrections channel is told. Only "
            "offices that have EVER relayed can go quiet, so a newly-enrolled "
            "office is never accused of being down.\n"
            "**•** **An office that enrolls here is dropped** from the 9 PM "
            "Intraday Knocks roster, so nobody gets the same board twice.\n"
            "**•** **The poster refuses to post as the wrong identity** — if "
            "Lucy 3's Slack token is not Lucy Reporting, it sends nothing.\n\n"
            "WHEN IT GOES RED\n"
            "**•** It publishes only on a tick that actually did something — "
            "posted, nudged, or failed. A quiet tick is not a run, so the card "
            "does not flicker green every two minutes on an empty Sunday."
        ),
        "post_run": {
            "message_success": "✅ Lucy ECOsystem Relay — every enrolled office is current.",
            "message_failed": "❌ Lucy ECOsystem Relay failed — see the log above.",
        },
    },
    # 🏢 Office Operations — New-Hire Swag Texts. Renders a custom upload →
    # preflight → send UI via the report-id hook in _render_report_card (not
    # the standard checklist/run-button flow). `actions` is present only to
    # satisfy the card schema; it's never used.
    {
        "id": "swag-welcome",
        "name": "New-Hire Swag Texts",
        "creator": "Megan & Claude",
        "emoji": "🎁",
        "color": "#6C5CE7",
        # 📲 Ops category → renders under the "OPS" divider on its day (not the
        # timed/morning-batch sections), so NO run-time is shown — it's a manual
        # task, not a scheduled auto-run.
        "category": "📲 Ops",
        "assignees": ["Office Operations"],
        # Manual weekly task: run Friday to text next Monday's new hires. The
        # weekly schedule just surfaces it on Friday's tile; self_scheduled +
        # hide_schedule keep it out of the 4am batch, the due-today counter, and
        # any time/DUE pills (a human runs it on demand, no fixed time).
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [4],   # Friday
            "estimated_minutes": 10,
        },
        "description": (
            "Upload the Friday new-hire roster screenshot → review names & "
            "phone numbers → text each hire a welcome message with their name "
            "handwritten on the swag-package card. Sends via iMessage from "
            "whatever machine runs the Hub."
        ),
        "actions": [
            {"label": "Open", "args_fn": (lambda: []), "primary": True},
        ],
    },
    {
        "id": "recruiting-audit",
        "name": "Recruiting Audit — /recruiting-audit",
        "creator": "Megan & Claude",
        "emoji": "\U0001F50E",
        "color": "#0F6E64",
        "category": "\U0001F4F2 Ops",
        "assignees": ["Lucy 2"],
        "sheet_url": "",
        "description": (
            "An office types /recruiting-audit in Slack, fills a short form "
            "once, and gets back a document: what their AppStream templates "
            "and their recruiters actually send, checked against their own "
            "address, phone and Zoom link \u2014 plus retention by who booked "
            "it. Emailed as well as posted."
        ),
        "breakdown": (
            "WHAT IT DOES\n"
            "**\u2022** `/recruiting-audit` opens a short form \u2014 office "
            "id, address, phone, Zoom link, meeting id, and where to email "
            "it. **Once per office**; after that it reads back what we hold "
            "and asks *is this still correct*.\n"
            "**\u2022** Checks the office's **AppStream templates**: dead "
            "links (the Cyrillic z\u043eom.us went out 4,783 times before a "
            "human spotted it), the wrong Zoom room, a wrong suite, block "
            "capitals, \u201cbase pay\u201d wording Raf ruled out, and "
            "activated templates with no opt-out.\n"
            "**\u2022** Checks what **recruiters actually sent**: grammar, "
            "spelling, questions dodged or pushed to the hiring manager, and "
            "a per-person list of what to raise.\n"
            "**\u2022** Shows **retention by who booked it**, each booker "
            "against their own trailing average \u2014 the split that found "
            "the AI going 52% to 26% in a day while every human held.\n\n"
            "WHAT IT WILL NOT DO\n"
            "**\u2022** A field left blank in the form **disables its check "
            "and says so**, in the report and in the Slack reply. Nothing "
            "passes for want of data \u2014 the audit can only call an "
            "address wrong if somebody told it the right one.\n"
            "**\u2022** It reads texts, calls and email. It cannot see what "
            "happened inside the interview.\n\n"
            "WHERE IT RUNS\n"
            "**\u2022** A branch in the Jiraiya listener (the same bot as "
            "`/dd` and `/knocks`) \u2014 one app, one token, no second "
            "process. The weekly refill runs Saturday 7am on Lucy 2."
        ),
        "assignee_note": (
            "Jiraiya answers the slash command; the Saturday refill and all "
            "AppStream pulls run on Lucy 2, which holds the session."
        ),
        "self_scheduled": True,
        "hide_schedule": False,
        "schedule": {
            "frequency": "weekly",
            "time": "7:00 AM",
            "time_label": "Sat 7 AM \u00b7 on demand via /recruiting-audit",
            "estimated_minutes": 45,
        },
        "checklist": [],
    },
    {
        "id": "applicant-stream-card",
        "name": "Applicant Stream Grade Card",
        "creator": "Megan & Claude",
        "emoji": "\U0001F4CB",
        "color": "#0F6E64",
        "category": "\U0001F4F2 Ops",
        "assignees": ["Lucy 2"],
        "sheet_url": "",
        "description": (
            "One grade card per ICD for their whole ApplicantStream: right "
            "address / Zoom / phone, AI replies and escalations, grammar in "
            "templates and texts, AI vs recruiter bookings and show-ups, "
            "days to book, best times, what moves show-ups, and a report "
            "card per recruiter. Every miss comes with the steps to fix it."
        ),
        "breakdown": (
            "WHAT IT CHECKS\n"
            "**•** **Address, Zoom link, phone** in every SMS + email "
            "template and the AI Settings page, against what the office "
            "gave us.\n"
            "**•** **AI texts + escalations**: how many replies send the "
            "office's own words (standard 31 on Don't Escalate), rows that "
            "answer with nothing, deflections, timed call promises, and the "
            "180 / 300 / 60 AI Preferences standard.\n"
            "**•** **Grammar + wording**: templates, saved replies and "
            "recruiter texts.\n"
            "**•** **AI vs recruiters**: % of bookings each, show-up "
            "rate each, and whether the gap holds at the same speed.\n"
            "**•** **Time to book**: resume processed → booked, "
            "texts sent before the 1st round, % booked a day or more late.\n"
            "**•** **Best times** + **what moves show-ups most**, "
            "ranked, with chance gaps marked.\n"
            "**•** **Recruiter report cards** from the weekly "
            "scorecards.\n\n"
            "HOW TO READ IT\n"
            "**•** Green / yellow / red per section, then **Do this "
            "first** (max 3), then every fix with the why and click-by-click "
            "steps.\n"
            "**•** **Grey = not checked**, never a pass. A pull older "
            "than 7 days shows **Re-pull before sending** at the top.\n\n"
            "WHERE IT RUNS\n"
            "**•** Read-only: builds from pulls already on disk / in the "
            "control sheet. Writes `output/applicant-stream-card-<id>.html`. "
            "Sends nothing yet."
        ),
        "assignee_note": (
            "Reads the AppStream pulls Lucy 2 already makes (calendar walk, "
            "SMS log, AI Settings, templates)."
        ),
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {"frequency": "on_demand", "estimated_minutes": 3},
        "checklist": [],
        "actions": [
            {
                "label": "Build grade cards",
                "icon": "▶",
                "primary": True,
                "help": "Build every office's card from what is already "
                        "pulled. Sends nothing.",
                "module": "automations.applicant_stream_card.run",
                "args_fn": lambda: ["--all"],
            },
        ],
    },
    {
        "id": "interview-audit-bot",
        "name": "2nd Round Interview Auditor — AO (24/7)",
        "creator": "Raf & Claude",
        "emoji": "🐺",
        # Amber = an ONGOING self-running job, matching the other continuous Ops
        # cards (sara-plus-issues, rc-autoread, bg-check-sync, resume-pushing).
        "color": "#F59E0B",
        "category": "📲 Ops",
        "assignees": ["Lucy 1"],
        # The card's link opens the live scorecard (public, no login).
        "sheet_url": "https://raffi127-ctrl.github.io/scorecard-9f3kx7q2/",
        "description": "Reps DM their 2nd-round interview recording → Gemini grades it → scored PDF back in ~90 sec. Keeps a live scorecard (office & rep rankings) and DMs Raf a daily 2 PM PDF with a retire/bring-back picker.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** A rep drops their 2nd-round interview recording in Slack → the "
            "bot grades it against our 11-frame framework and DMs back a scored "
            "PDF (Posture / D2D / Pay / Overall) in **~60–90 sec**.\n"
            "**•** Fastest way to send: Voice Memos → ⋯ → Share → Slack → "
            "**Lucy**. Slack's share list doesn't show the bot, so Lucy hands it "
            "over (every minute, Lucy 1) and the scorecard still comes back in the "
            "rep's own auditor chat.\n"
            "**•** Before sending a score it asks the rep their **owner**, so every "
            "submission is credited to the right office.\n"
            "**•** Keeps a **live scorecard** — office & rep rankings, submissions, "
            "and the weekly trend — always current:\n"
            "https://raffi127-ctrl.github.io/scorecard-9f3kx7q2/\n"
            "**•** DMs Raf a **daily 2 PM PDF** of the scorecard, with a "
            "**manage-reps picker**: retire reps who've left, or bring a retired "
            "rep back with all their data.\n"
            "**•** DMs Raf a **6 PM per-owner digest** — one PDF per office/ICD "
            "(labeled up top) bundling all of that office's scorecards from the "
            "day (office sends 5 → all 5 in one PDF).\n"
            "**•** A retired rep who submits again returns automatically, starting "
            "fresh at 1 submission.\n\n"
            "WHEN IT RUNS\n"
            "**Continuously, 24/7** on Lucy 1 (its own LaunchAgent — separate from "
            "the 4 AM orchestrator). The daily digest fires at **2 PM Central**. A "
            "quiet card is the *normal, healthy* state."
        ),
        "assignee_note": "Runs 24/7 on Lucy 1 (the mini) as its own service, independent of the 4 AM orchestrator. Not a Hub-run report — nothing to trigger from here.",
        # Continuous service: self_scheduled + hide_schedule keep it out of the
        # 4am batch, the due-today counter, and time/DUE pills (no single run time).
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {
            "frequency": "daily",
            "time": "2:00 PM",
            "time_label": "24/7 · 2 PM digest",
            "estimated_minutes": 1,
        },
        "checklist": [],
    },
    {
        "id": "interview-audit-bot-colten",
        "name": "2nd Round Interview Auditor — SSO (24/7)",
        "creator": "Colten & Claude",
        "emoji": "🎙️",
        # Amber = an ONGOING self-running job, matching the other continuous Ops
        # cards. Second workspace instance of the audit bot (Colten's Slack).
        "color": "#F59E0B",
        "category": "📲 Ops",
        "assignees": ["Lucy 1"],
        # The card's link opens Colten's live scorecard (public, no login).
        "sheet_url": "https://raffi127-ctrl.github.io/colten-scorecard-x8k3/",
        "description": "Colten's workspace instance. Reps DM their 2nd-round interview recording → Gemini grades it → scored PDF back in ~90 sec. Keeps a live scorecard (office & rep rankings) and DMs Colten a daily 2 PM PDF with a retire/bring-back picker.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Same bot as the main 2nd Round Interview Auditor, running as its "
            "own isolated instance in **Colten's Slack workspace** (separate roster, "
            "scorecard, and tokens).\n"
            "**•** A rep DMs their 2nd-round interview recording → the bot grades it "
            "against our 11-frame framework and DMs back a scored PDF (Posture / D2D "
            "/ Pay / Overall) in **~60–90 sec**.\n"
            "**•** Before sending a score it asks the rep their **owner**, so every "
            "submission is credited to the right office.\n"
            "**•** Keeps a **live scorecard** — office & rep rankings, submissions, "
            "and the weekly trend — always current:\n"
            "https://raffi127-ctrl.github.io/colten-scorecard-x8k3/\n"
            "**•** DMs **Colten** a **daily 2 PM PDF** of the scorecard, with a "
            "**manage-reps picker**: retire reps who've left, or bring a retired "
            "rep back with all their data.\n"
            "**•** DMs Colten a **6 PM per-owner digest** — one PDF per office/ICD "
            "(labeled up top) bundling all of that office's scorecards from the "
            "day (office sends 5 → all 5 in one PDF).\n"
            "**•** A retired rep who submits again returns automatically, starting "
            "fresh at 1 submission.\n\n"
            "WHEN IT RUNS\n"
            "**Continuously, 24/7** on Lucy 1 (its own LaunchAgent — separate from "
            "the 4 AM orchestrator). The daily digest fires at **2 PM Central**. A "
            "quiet card is the *normal, healthy* state."
        ),
        "assignee_note": "Runs 24/7 on Lucy 1 (the mini) as its own service in Colten's workspace, independent of the 4 AM orchestrator. Not a Hub-run report — nothing to trigger from here.",
        # Continuous service: self_scheduled + hide_schedule keep it out of the
        # 4am batch, the due-today counter, and time/DUE pills (no single run time).
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {
            "frequency": "daily",
            "time": "2:00 PM",
            "time_label": "24/7 · 2 PM digest",
            "estimated_minutes": 1,
        },
        "checklist": [],
    },
    {
        "id": "lucy-transcriber",
        "name": "Lucy Pitch Auditor (24/7)",
        "creator": "Raf & Claude",
        "emoji": "📝",
        # Amber = an ongoing self-running job, like the other 24/7 Ops cards.
        "color": "#F59E0B",
        "category": "📲 Ops",
        "assignees": ["Lucy 3"],
        "description": "Reps DM the Lucy Pitch Auditor bot a recording of their door pitch → she DMs back who said what (🟦 Rep / 🟧 Customer) and the talk-time split, and sends Raf a copy. His feedback replies are saved so she can learn what closes deals.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** A rep records their pitch (Voice Memos or a Slack audio clip) "
            "and **DMs it to Lucy Pitch Auditor** — same idea as the 2nd-round "
            "auditor bot.\n"
            "**•** She answers \"Got it\" right away, and a minute or two later "
            "replies with the transcript — every line marked 🟦 **Rep** or "
            "🟧 **Customer** with the time — plus how much each side talked.\n"
            "**•** **Raf gets a copy** in his DM with the bot. Whatever he "
            "replies under it is saved next to the transcript — that's what "
            "she'll learn from later (Phase 2: what to look out for to close "
            "more deals).\n\n"
            "HOW GOOD IS IT\n"
            "**•** Words: transcribed on Lucy's own machine (free). English only "
            "for now.\n"
            "**•** Who said what: tested on 6 real two-person calls — **95% of "
            "talk time** on the right person. The misses are one-word replies "
            "(\"okay\", \"yeah\").\n\n"
            "WHEN IT RUNS\n"
            "**Always on, 24/7** on Lucy 3, in the background. A quiet card is "
            "normal — it only lights up when a transcript goes out."
        ),
        "assignee_note": "Runs 24/7 on Lucy 3 as its own Slack bot (deploy/com.alphalete.lucy-transcriber.plist, KeepAlive), not the 4 AM orchestrator. Not a Hub-run report — nothing to trigger from here.",
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {
            "frequency": "daily",
            "time": "12:00 AM",
            "time_label": "24/7 · always on",
            "estimated_minutes": 1,
        },
        "checklist": [],
    },
    {
        "id": "due-diligence-bot",
        "name": "Due Diligence Bot — Jiraiya (24/7)",
        "creator": "Raf & Claude",
        "emoji": "🐸",
        # Amber = ongoing self-running job, like the other continuous Ops bots.
        "color": "#F59E0B",
        "category": "📲 Ops",
        "assignees": ["Lucy 1"],
        # The card's link opens the DD log sheet (one tab per ICD).
        "sheet_url": "https://docs.google.com/spreadsheets/d/1RB07z5xmXBzFgKPRmbvqsvbFJ4yymrsk2z0tkMeCbpQ/edit",
        "description": "Type /dd in Slack → fill in ICD, leader & team → Jiraiya pulls their last 8 weeks of fiber, wireless, cancel & churn from Tableau and DMs back a rendered 3-chart image, logging it to the ICD's tab. The same bot also answers /knocks: pick an office and a day — or a stretch of days — and get that knock board back in a DM, with Chan's totals on it for comparison.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Any leader types **/dd** in Slack → a popup opens (ICD / Leader "
            "/ Team) → hit **Summon Jiraiya**.\n"
            "**•** Jiraiya pulls the team's **last 8 weeks** of New Internet + "
            "Wireless sales, cancel rates, and churn from Tableau, and **DMs back "
            "a 3-chart image** (New INT / Wireless / Total Sales) for review.\n"
            "**•** Logs the block to that **ICD's tab** in the DD sheet — newest on "
            "top, older pulls scroll down (a running log, never erased).\n"
            "**•** Names are matched loosely (short → Tableau names); any it can't "
            "match are flagged so you can fix the spelling.\n"
            "**•** Replies only to **you** in a DM — never posts in the channel.\n\n"
            "ALSO: /knocks\n"
            "**•** Type **/knocks** → pick **whose office** and **which day** "
            "(defaults to yesterday) → the knock board comes back in a DM, the "
            "same one the morning thread posts.\n"
            "**•** A third box, **Through which day?**, is optional — leave it "
            "blank for a single day, or pick an end date to get one board "
            "covering the whole stretch (counts added up, up to 31 days).\n"
            "**•** Usually instant: it answers from what the morning run already "
            "pulled. Only an older day needs a live Ownerville pull, and it waits "
            "its turn behind the scheduled reports instead of taking their "
            "session away.\n"
            "**•** Every board carries **Chan Park's totals** as a comparison "
            "line above the office's own, the same way the morning board "
            "does.\n"
            "**•** A **wireless office** comes back as a TeleMapper Knocks "
            "board — knock times and gaps, no knock counts, because its reps "
            "don't disposition and Ownerville has no counts to give. One "
            "board, not two.\n"
            "**•** An office we have no Ownerville access to says so plainly — "
            "that one is a permissions gap, not a spelling mistake.\n\n"
            "ALSO: /personality\n"
            "**•** Type **/personality** → a popup shows four words and "
            "**1/40** on top → tap the one that fits you best and the next "
            "four pop up (a **Back** button fixes a mis-tap). It asks your "
            "name and ICD owner first.\n"
            "**•** Jiraiya DMs back your type (Popular Sanguine, Powerful "
            "Choleric, Perfect Melancholy or Peaceful Phlegmatic), your "
            "second type, a score bar for all four, and what your type means.\n"
            "**•** A **Share with your upline** button under the result sends "
            "it to anyone in Slack. Every result is also logged to the **Lucy Personality** "
            "tab of AUTOMATION MASTER (name, ICD owner, primary, secondary).\n"
            "**•** Based on Florence Littauer's Personality Plus test. The "
            "words and write-ups live in automations/personality/questions.json.\n\n"
            "FOR FRONT DESK / ADMIN APPLICANTS\n"
            "**•** Send them **lucyeco.streamlit.app/work-style-evaluation** "
            "(no Slack needed). Same test, called a Work Style Evaluation; they see a thank you, not their score.\n"
            "**•** Lucy emails Raf, Megan and Aisha their name, contact info, "
            "front desk fit, five trait scores and what to ask about in the "
            "interview. Also logged on the **Admin Applicants** tab of "
            "AUTOMATION MASTER.\n\n"
            "WHEN IT RUNS\n"
            "**Continuously, 24/7** on Lucy 1 (its own LaunchAgent, separate from "
            "the 4 AM orchestrator). A nightly **3 AM** pre-harvest caches the data "
            "so requests come back in seconds. A quiet card is the normal, healthy "
            "state."
        ),
        "assignee_note": "Runs 24/7 on Lucy 1 (the mini) as its own Socket Mode service, independent of the 4 AM orchestrator. Triggered by /dd, /knocks or /personality in Slack — nothing to run from here.",
        # Continuous service: keep it out of the 4am batch + time/DUE pills.
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {
            "frequency": "daily",
            "time": "3:00 AM",
            "time_label": "24/7 · 3 AM harvest",
            "estimated_minutes": 1,
        },
        "checklist": [],
    },
    {
        # Promoted from an auto-registered library row (Megan 2026-08-19) so it
        # renders like the other Ops cards — the library path does not apply a
        # card's `color`, which is why it sat white next to the amber ones.
        "id": "enrollment_pending_check",
        # Cadence in the name, same pattern as Sara+ / RingCentral above.
        "name": "Pending Enrollments Check (Hourly)",
        "creator": "Megan & Claude",
        "emoji": "📋",
        # Amber = an ONGOING self-running job, matching the other continuous Ops
        # cards (sara-plus-issues, rc-autoread, stf-field-check, bg-check-sync).
        "color": "#F59E0B",
        # 📲 Ops category → renders under the "OPS" divider.
        "category": "📲 Ops",
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "enrollment_pending_check",
        "description": "Safety net for office onboarding — every hour from 9 AM to 10 PM it checks the 'Office Onboarding' sheet and posts to the corrections channel if an enrollment is sitting un-applied. A quiet card is the normal, healthy state.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Reads the **Office Onboarding** sheet and looks for an "
            "enrollment that has been submitted but never applied.\n"
            "**•** If it finds one, it posts to the corrections channel so it "
            "gets picked up the same day.\n"
            "**•** Finds nothing → says nothing. It never writes anything.\n\n"
            "WHY IT EXISTS\n"
            "Section EDITS (Thread Builder) sync themselves each morning, but a "
            "BRAND-NEW office needs a reviewed `office_onboarding.apply --write` "
            "plus a commit — it rewrites the committed registry and "
            "schedule_config, so it is deliberately NOT auto-applied at 4am. "
            "This is what stops a new office sitting unnoticed in the meantime. "
            "Apply the flagged ones via the **apply_enrollments** handle.\n\n"
            "WHEN IT RUNS\n"
            "**Hourly, 9 AM–10 PM**, on its own LaunchAgent "
            "(com.alphalete.enrollment-pending-hourly). It used to run once in "
            "the 4am batch, which meant an enrollment added at 9:05am waited a "
            "full day to be noticed (Megan 2026-08-19). Nothing overnight — a "
            "2am enrollment is caught by the 9 AM pass."
        ),
        "assignee_note": "Runs unattended on Lucy 1 (the mini) as a LaunchAgent. Nothing to run from here.",
        # Hourly self-runner: self_scheduled + hide_schedule keep it out of the
        # 4am batch, the due-today counter, and any time/DUE pills — there is no
        # single run time to show (same treatment as sara-plus-issues).
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {
            "frequency": "daily",
            "time": "9:00 AM",
            "time_label": "hourly 9 AM–10 PM",
            "estimated_minutes": 1,
        },
        "checklist": [],
    },
    {
        # Card id == registry id, so hub_publish._HUB_CARD maps it to itself.
        "id": "relay_archive",
        "name": "Relay Archive (Nightly)",
        "creator": "Megan & Claude",
        "emoji": "🗄️",
        # Amber = an ONGOING self-running job, like the other continuous Ops cards.
        "color": "#F59E0B",
        "category": "📲 Ops",
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        # The registry entry runs the module WITHOUT --apply, so the Hub's Run
        # button only previews -- it can never empty a cell.
        "run_rerun_id": "relay_archive",
        "description": "Keeps the workbook every office computer sends its numbers to small, so uploads stay fast. Every night it moves old error messages and old door-knock details to a backup workbook. Sales history is never touched.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** **ICD Faults** rows older than **7 days**: the long error "
            "text (Detail) moves to the archive.\n"
            "**•** **ICD Knocks** rows older than **14 days**: the door-knock "
            "detail (Rows JSON + Tracker JSON) moves to the archive.\n"
            "**•** Each row is copied whole to **Lucy Access App — Archive** "
            "first, checked, and only then emptied. No row is ever deleted or "
            "moved, so every office still shows as having sent.\n"
            "**•** **ICD Relay** (sales) is never touched — the ICD sales "
            "board site reads every week of it.\n\n"
            "WHY IT EXISTS\n"
            "Nothing ever trimmed these tabs. By 11/18 they held 26 MB, every "
            "upload read them, and 42 offices timed out at once (931 times on "
            "11/17).\n\n"
            "IF YOU NEED AN OLD DAY BACK\n"
            "`--restore YYYY-MM-DD --tab \"ICD Knocks\" --apply` puts that day's "
            "cells back (only into empty cells).\n\n"
            "WHEN IT RUNS\n"
            "**Every night, 2:00 AM**, on Lucy 1 (com.alphalete.relay-archive): "
            "after the last office stops sending, before the 4 AM run."
        ),
        "assignee_note": "Runs unattended on Lucy 1 as a LaunchAgent. Run here = preview only.",
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            "time": "2:00 AM",
            "time_label": "nightly 2 AM CST",
            "estimated_minutes": 3,
        },
        "checklist": [],
    },
    {
        "id": "sara-plus-issues",
        # Cadence in the name, same as the RingCentral Auto-Read card. The
        #   are non-breaking spaces so "(Q 5 Min)" wraps as ONE clean unit
        # onto line 2 of the This Week strip pill instead of breaking mid-phrase.
        "name": "Sara+ Issue Escalation (Q 5 Min)",
        "creator": "Raf & Claude",
        "emoji": "🚨",
        # Amber = an ONGOING self-running job, matching the other continuous Ops
        # cards (rc-autoread, stf-field-check, bg-check-sync, resume-pushing).
        "color": "#F59E0B",
        # 📲 Ops category → renders under the "OPS" divider.
        "category": "📲 Ops",
        "assignees": ["Lucy 1"],
        "description": "Watches #saraplus-issues on Slack — when anyone posts a screenshot of a Sara+ problem, it emails Sara+ support automatically with the screenshots attached, then replies ✅ in the thread.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Checks the **#saraplus-issues** Slack channel **every 5 "
            "minutes, 24/7** (nights included — that's when an outage hurts "
            "most).\n"
            "**•** When anyone in that channel posts screenshot(s) of a Sara+ "
            "problem, it emails **support@saraplus.com** — subject "
            "**Sara+ Issue — <date>**, CC'ing Raf, Alphalete Marketing, and "
            "Twaddle.\n"
            "**•** The email body is **exactly what the person typed** "
            "(spelling/grammar tidied, wording never changed), and **every** "
            "screenshot on that post is attached.\n"
            "**•** Replies in the thread with a ✅ confirming the email went "
            "out, so the reporter knows it's handled.\n"
            "**•** Remembers what it already sent, so an issue is never "
            "emailed twice.\n\n"
            "HOW TO POST AN ISSUE\n"
            "Put the note **and** the screenshots in **ONE message** — a "
            "message with the pictures added as a thread reply underneath "
            "won't be read correctly.\n\n"
            "WHEN IT RUNS\n"
            "**Continuously, every 5 minutes.** A quiet card is the *normal, "
            "healthy* state — it only records activity when an issue was "
            "actually escalated."
        ),
        "assignee_note": "Runs unattended on Lucy 1 (the mini) as a LaunchAgent.",
        # Continuous 5-min poller: self_scheduled + hide_schedule keep it out of
        # the 4am batch, the due-today counter, and any time/DUE pills (there's
        # no single run time to show).
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {
            "frequency": "daily",
            # Runs every 5 min around the clock, so a bare time would read as if
            # it fires once. time_label shows the real window at a glance (same
            # pattern as rc-autoread); schedule.time stays the sortable start
            # (midnight, since there's no start/stop window) for card ordering.
            "time": "12:00 AM",
            "time_label": "24/7",
            "estimated_minutes": 1,
        },
        # The dedupe state file is PER-MACHINE, so a laptop run could re-send an
        # escalation the mini already sent. Route any Hub "play" to Lucy 1 via
        # the mini-control queue so it always uses the mini's state.
        "run_machine": "Lucy 1",
        "run_rerun_id": "sara_down",
        "checklist": [],
        "post_run": {
            "message_success": "✅ Checked #saraplus-issues. Any new screenshot posted there has been emailed to Sara+ support.",
            "message_failed": "❌ Check failed. See the log above — the 5-minute job keeps running regardless.",
        },
        "actions": [
            {
                "label": "Check Now",
                "icon": "▶",
                "primary": True,
                "help": "Checks the channel right now instead of waiting for the next 5-minute run. Emails Sara+ support if a new screenshot is waiting.",
                "module": "automations.sara_down.run",
                "args_fn": (lambda: []),
            },
        ],
    },
    {
        # Megan 2026-11-08: "make it a hub card" -- the office admin logins for
        # the Lucy BG✔️ Send extension, without terminal commands. The form
        # is dashboard._render_office_admin_logins (hooked on this id); the
        # Show button lists every login.
        "id": "office-admin-logins",
        "name": "Office Admin Logins (Background Checks)",
        "creator": "Megan",
        "emoji": "🛡️",
        "color": "#1F6FB2",
        "category": "🎯 Recruiting",
        "description": "Make and manage the logins office admins use in the Lucy BG✔️ Send extension to send Sterling background checks, and approve each office's ApplicantStream accounts.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** **Add an admin**: name + office → a username and a simple password to hand them.\n"
            "**•** **Change an admin**: new password, switch live/test, or turn the login off.\n"
            "**•** **Office accounts**: which ApplicantStream accounts an office may send from. "
            "This is the guard: any other calendar sends nothing.\n\n"
            "WHAT THE ADMIN DOES\n"
            "Installs Lucy BG✔️ Send from the Chrome Web Store link, clicks the Lucy icon "
            "and signs in once. New logins start in **test mode** unless you tick live.\n\n"
            "BEFORE AN OFFICE CAN SEND\n"
            "The ICD's ECO machine runs the Sterling setup link once: "
            "https://raffi127-ctrl.github.io/Alphalete-Reporting-Hub/sterling-setup.html"
        ),
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {"frequency": "weekly", "weekdays": [], "time": "On demand",
                     "time_label": "On demand", "estimated_minutes": 1},
        "checklist": [],
        "post_run": {
            "message_success": "✅ Listed every admin login above.",
            "message_failed": "❌ Couldn't read the logins. See the log above.",
        },
        "actions": [
            {
                "label": "Show every admin login",
                "icon": "📋",
                "primary": True,
                "help": "Lists every office admin login: office, live or test, last sign-in.",
                "module": "automations.office_admin.relay_admins",
                "args_fn": (lambda: ["--list"]),
            },
        ],
    },
    {
        "id": "lucy-broadcast",
        "name": "Lucy Broadcast (Q 5 Min)",
        "creator": "Raf & Claude",
        "emoji": "📣",
        # Amber = ongoing self-running job, like sara-plus-issues.
        "color": "#F59E0B",
        "category": "📲 Ops",
        "assignees": ["Lucy 1"],
        "description": "Post once in the broadcast Slack channel — Lucy sends it to every set Slack channel and iMessage group, then replies ✅ in the thread.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Checks the broadcast Slack channel **every 5 minutes, "
            "24/7**.\n"
            "**•** Every new post (text, pictures, files) is sent **as Lucy** "
            "to each Slack channel and iMessage group on the list.\n"
            "**•** Replies ✅ in the thread listing where it went. If a spot "
            "fails for 30 min it replies ⚠️ naming it.\n"
            "**•** Never sends the same post twice.\n\n"
            "HOW TO POST\n"
            "Put the text **and** pictures in **ONE message**. Pictures added "
            "as a thread reply are not sent. Fix a typo within a minute and "
            "the fixed version goes out.\n\n"
            "TO CHANGE WHERE IT GOES\n"
            "Reply in the channel's **how-it-works thread**, one per reply: "
            "type **#** and pick a Slack channel, or write a text group's "
            "name exactly as it shows in Messages. **Delete** that reply (or "
            "reply \"remove …\") to take it off. Lucy re-reads the thread "
            "every run and replies with the current list.\n\n"
            "WHEN IT RUNS\n"
            "**Continuously, every 5 minutes.** A quiet card means nothing "
            "new was posted."
        ),
        "assignee_note": "Runs unattended on Lucy 1 (the mini) as a LaunchAgent.",
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {
            "frequency": "daily",
            "time": "12:00 AM",
            "time_label": "24/7",
            "estimated_minutes": 1,
        },
        # Per-machine dedupe state + iMessage = Lucy 1 only.
        "run_machine": "Lucy 1",
        "run_rerun_id": "lucy_broadcast",
        "checklist": [],
        "post_run": {
            "message_success": "✅ Checked the broadcast channel. Any new post has been sent out.",
            "message_failed": "❌ Check failed. See the log above — the 5-minute job keeps running regardless.",
        },
        "actions": [
            {
                "label": "Check Now",
                "icon": "▶",
                "primary": True,
                "help": "Checks the broadcast channel right now instead of waiting for the next 5-minute run.",
                "module": "automations.lucy_broadcast.run",
                "args_fn": (lambda: []),
            },
        ],
    },
    {
        "id": "lucy-new-year",
        "name": "Lucy's Happy New Year (Midnight)",
        "creator": "Megan & Claude",
        "emoji": "🎆",
        "color": "#F59E0B",
        "category": "📲 Ops",
        "assignees": ["Lucy"],
        "description": "Lucy says Happy New Year in every office's sales channel at midnight — their midnight, not ours.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** One message from Lucy in **every enrolled office's sales "
            "channel**, at **12:00 AM on January 1 in that office's own time "
            "zone**.\n"
            "**•** It is handed to Slack ahead of time. **Slack delivers it**, so "
            "nothing has to be awake at midnight.\n"
            "**•** An office that doesn't have a sales channel approved yet is "
            "skipped.\n\n"
            "THE WORDS\n"
            "Megan approves every word. **Preview To My DM** shows the exact "
            "message, from Lucy, to Megan only.\n\n"
            "WHEN IT RUNS\n"
            "**Once a year, set by hand.** Press **Set For Midnight** any time "
            "before December 31, 11 PM Central. Pressing it twice never sends "
            "it twice."
        ),
        "assignee_note": "Any Lucy can set it. Slack does the midnight part.",
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {
            "frequency": "daily",
            "time": "12:00 AM",
            "time_label": "Jan 1, midnight",
            "estimated_minutes": 1,
        },
        "run_rerun_id": "new_year_midnight",
        "checklist": [],
        "post_run": {
            "message_success": "✅ Done. See the log above for each sales channel.",
            "message_failed": "❌ At least one sales channel didn't take it. See the log above.",
        },
        "actions": [
            {
                "label": "Preview To My DM",
                "icon": "👀",
                "primary": True,
                "help": "Sends the exact message to Megan's DM only. No sales channel gets anything.",
                "module": "automations.new_year_post.run",
                "args_fn": (lambda: ["--preview"]),
            },
            {
                "label": "Set For Midnight",
                "icon": "🎆",
                "help": "Hands the message to Slack for every sales channel, each at its own midnight. Safe to press again.",
                "module": "automations.new_year_post.run",
                "args_fn": (lambda: ["--schedule"]),
            },
            {
                "label": "Cancel It",
                "icon": "✖",
                "help": "Takes back every message that is set and hasn't gone out yet.",
                "module": "automations.new_year_post.run",
                "args_fn": (lambda: ["--cancel"]),
            },
        ],
    },
    {
        "id": "holiday-hours-check",
        "name": "Holiday Hours Check",
        "creator": "Megan & Claude",
        "emoji": "📅",
        "color": "#F59E0B",
        "category": "📲 Ops",
        "assignees": ["Lucy"],
        "description": "Three days before a major holiday, Lucy asks each owner if their hours are changing.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** **Three days before a major holiday**, Lucy sends **one "
            "message to each owner** in their group DM with Megan and Eve: are "
            "your hours changing, reply with your start and end time.\n"
            "**•** It tells them the hours Lucy has for them now.\n"
            "**•** One message per owner, even with two offices. Nobody is "
            "asked twice.\n\n"
            "THE HOLIDAYS\n"
            "Memorial Day, the 4th of July, Labor Day, Thanksgiving and the day "
            "after, Christmas Eve and Christmas Day, New Year's Eve and New "
            "Year's Day.\n\n"
            "WHAT HAPPENS WITH THE ANSWER\n"
            "**•** Lucy reads the reply in that DM. A clear one, like **12 to "
            "8**, **off** or **no change**, she sets herself and says back "
            "what she set. Her boards and call-outs follow it that day.\n"
            "**•** One she can't read exactly, she hands to **Megan and Eve** "
            "in the thread. Either of you can type the hours there and she "
            "sets them.\n"
            "**•** Early hours and a worked Sunday are followed too: on a "
            "holiday each office's own computer reads knocks from **7:00 AM "
            "to 10:00 PM**.\n"
            "**•** Only three things still go to Megan and Eve: a start "
            "before **7:00 AM**, an end later than the office's normal last "
            "board, or an office whose computer hasn't taken the update yet. "
            "She won't promise a board she can't post.\n"
            "**•** She never guesses.\n\n"
            "WHEN IT RUNS\n"
            "**The question goes at 10:00 AM Central.** After that Lucy checks "
            "for answers every 15 minutes until the holiday is over."
        ),
        "assignee_note": "Runs on Lucy 5. About six asks a year.",
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {
            "frequency": "daily",
            "time": "10:00 AM",
            "time_label": "3 days before a holiday",
            "estimated_minutes": 2,
        },
        "run_rerun_id": "holiday_hours_ask",
        "checklist": [],
        "post_run": {
            "message_success": "✅ Done. See the log above for who would be asked.",
            "message_failed": "❌ Something went wrong. See the log above.",
        },
        "actions": [
            {
                "label": "Preview To My DM",
                "icon": "👀",
                "primary": True,
                "help": "Sends the next holiday's message to Megan's DM only. No owner gets anything. Reply to it there to try Lucy's answers.",
                "module": "automations.holiday_hours_ask.run",
                "args_fn": (lambda: ["--preview"]),
            },
            {
                "label": "Show The Calendar",
                "icon": "📅",
                "help": "Lists the next holidays and the day each one is asked about. Sends nothing.",
                "module": "automations.holiday_hours_ask.run",
                "args_fn": (lambda: ["--calendar"]),
            },
        ],
    },
    {
        "id": "charter-uploads",
        "name": "Charter Uploads (IDs + BG reports)",
        "creator": "Megan & Claude",
        "emoji": "🪪",
        # Amber = ongoing self-running job, like lucy-translate.
        "color": "#F59E0B",
        "category": "🎯 Recruiting",
        "assignees": ["Lucy 1"],
        "description": "Puts each showed Spectrum rep's photo ID and Sterling report on their Charter profile in OwnerVille, and ticks the OBCL.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** **IDs, from 2pm:** looks for the day's ID email (the "
            "CamScanner link) in reception's inbox **every 15 minutes**.\n"
            "**•** **Not in at 2pm?** Lucy texts **ORIENTATION CREW - Real** "
            "once that it hasn't been sent yet.\n"
            "**•** **Once it's in:** each showed Spectrum rep's photo ID is "
            "cut out, checked, and put on Charter's **Government ID** row. "
            "**ID Uploaded** gets ticked on the OBCL.\n"
            "**•** **BG reports:** Raf's computer downloads each rep's passed "
            "Sterling report and puts it on Charter's **Background Check** "
            "row. **BG Report Uploaded** gets ticked.\n"
            "**•** **Privacy Notice, every hour:** once a rep signs it on "
            "Charter (the row reads **Uploaded**), **Privacy Notice Signed** "
            "gets ticked on the OBCL.\n"
            "**•** A row that already says **Uploaded** is never replaced.\n\n"
            "WHO IT SKIPS\n"
            "AT&T reps, no-shows, anyone whose ID isn't in the batch, and "
            "anyone whose BG isn't **Passed** yet.\n\n"
            "WHEN IT RUNS\n"
            "**Every 15 minutes, 8am–8pm.** A quiet card means nothing new "
            "to upload."
        ),
        "assignee_note": "Runs unattended on Lucy 1 as a LaunchAgent; the BG half runs on Raf's computer.",
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {
            "frequency": "daily",
            "time": "2:00 PM",
            "time_label": "Every 15 min",
            "estimated_minutes": 5,
        },
        # Reception's Gmail token, Raf's OwnerVille, the group text and the
        # Claude key all live on Lucy 1.
        "run_machine": "Lucy 1",
        "run_rerun_id": "charter_uploads",
        "checklist": [],
        "post_run": {
            "message_success": "✅ Checked. Anyone owed an ID or BG report upload got it.",
            "message_failed": "❌ Check failed. See the log above — the 15-minute job keeps running regardless.",
        },
        "actions": [
            {
                "label": "Check Now",
                "icon": "▶",
                "primary": True,
                "help": "Runs the 15-minute check right now.",
                "module": "automations.charter_uploads.run",
                "args_fn": (lambda: ["--watch", "--live"]),
            },
        ],
    },
    {
        "id": "lucy-translate",
        "name": "Lucy Translate (ARS channels)",
        "creator": "Megan & Claude",
        "emoji": "🇺🇸",
        # Amber = ongoing self-running job, like lucy-broadcast.
        "color": "#F59E0B",
        "category": "📲 Ops",
        "assignees": ["Lucy 3"],
        "description": "Someone posts in Spanish in #ars-team-announcements or #ars-team-random — Lucy replies in the thread with it in English.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Checks **#ars-team-announcements** and **#ars-team-random** "
            "**every minute, 24/7**.\n"
            "**•** Every new post in Spanish gets a reply **in its thread** "
            "from Lucy: 🇺🇸 *In English:* + the translation.\n"
            "**•** Posts already in English get nothing.\n"
            "**•** One-word greetings (**Hola**, **Buenas**, **Chau** — even "
            "with a tag or emoji) get nothing.\n"
            "**•** Workflow posts (the daily EOD retention form) are skipped.\n"
            "**•** Fix the post later and Lucy fixes her reply — never a "
            "second one.\n"
            "**•** Nobody gets pinged twice: @names and @channel in the post "
            "are plain text in Lucy's reply.\n\n"
            "TO ADD A CHANNEL\n"
            "Invite **Lucy Reporting** to it, then add its ID to "
            "`automations/lucy_translate/config.py`. Posts already there are "
            "skipped; new ones get translated.\n\n"
            "WHEN IT RUNS\n"
            "**Continuously, every minute.** A quiet card means no new Spanish "
            "posts."
        ),
        "assignee_note": "Runs unattended on Lucy 3 as a LaunchAgent.",
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {
            "frequency": "daily",
            "time": "12:00 AM",
            "time_label": "24/7",
            "estimated_minutes": 1,
        },
        # Per-machine dedupe state + Lucy 3's Claude key.
        "run_machine": "Lucy 3",
        "run_rerun_id": "lucy_translate",
        "checklist": [],
        "post_run": {
            "message_success": "✅ Checked the ARS channels. Any new Spanish post has its English reply.",
            "message_failed": "❌ Check failed. See the log above — the 1-minute job keeps running regardless.",
        },
        "actions": [
            {
                "label": "Check Now",
                "icon": "▶",
                "primary": True,
                "help": "Checks both ARS channels right now instead of waiting for the next minute.",
                "module": "automations.lucy_translate.run",
                "args_fn": (lambda: []),
            },
        ],
    },
    {
        "id": "recruiting",
        # LAST STEP = the Focus Report Fixer (Mondays 18:00, Lucy 4): a gate
        # behind the fill, not a card of its own (Eve 2026-10-19).
        "phases": ["recruiting", "focus-report-fixer"],
        "name": "ATT Program - Focus Report (Raf)",
        "creator": "Megan",
        "emoji": "🎯",
        "color": "#FF6B6B",
        "category": "🎯 Recruiting",
        "description": "Pulls funnel metrics from ApplicantStream, fills the mass-report Sheet across ~52 ICD office tabs.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Provides a **week-over-week** overview of the recruiting "
            "numbers for selected ICDs.\n\n"
            "WHEN IT RUNS\n"
            "**Mondays.** Each run fills the most recently finished week.\n\n"
            "TO ADD AN ICD\n"
            "**1.**  Add a tab and label it the ICD's name — it must match "
            "the **AppStream name** exactly.\n"
            "**2.**  Make sure the **Lucy Reports** AppStream login has access "
            "to that ICD.\n"
            "✅  Claude auto-adds the template and fills in that ICD's data "
            "on the next run.\n\n"
            "IF AN ICD IS SKIPPED\n"
            "It most likely isn't in AppStream — check that the **Lucy Reports** "
            "login can see it."
        ),
        # Deep-links to the Focus Report tab this run fills (same workbook as
        # SHEET_URL; inline so the shared constant / Financial Report card
        # keep their own link).
        "sheet_url": SHEET_URL + "?gid=845564380#gid=845564380",
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "weekly",
            "weekdays": [0],  # Monday
            # Runs in the Monday 4am orchestrator flow (att_focus_raf), not at a
            # fixed clock — show the batch label, not a set time (Megan 2026-07-28).
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 15,
        },
        # Fully unattended via patchright (Lucy Reports AppStream + ownerville
        # Tableau) — no pre-flight clicks. Empty list hides the section.
        "checklist": [],
        "post_run": {
            "message_success": "✅ Recruiting report run complete — the Lucy Reports login reaches every ICD, so it's all done in one run.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run This Week",
                "icon": "▶",
                "primary": True,
                "help": "Fills the most recent WE Sunday column",
                "module": "automations.recruiting_report.run",
                "args_fn": lambda: ["--week", _last_completed_we_sunday().isoformat()],
            },
            {
                "label": "Backfill Last 10 Weeks (one office)",
                "icon": "🔁",
                "needs_text": True,
                "text_label": "Office tab name (exact match)",
                "help": "Fill any empty cells in the last 10 weeks for ONE office. Won't overwrite existing data.",
                "module": "automations.recruiting_report.backfill_blanks",
                "args_fn": lambda name: ["--weeks", "10", "--only", name],
            },
            {
                "label": "Run a Specific Past Week",
                "icon": "📆",
                "needs_date": True,
                "help": "Pick a WE Sunday to fill",
                "module": "automations.recruiting_report.run",
                "args_fn": lambda d: ["--week", (d - dt.timedelta(days=7)).isoformat()],
            },
            {
                "label": "Run for One Office (pick a week)",
                "icon": "🎯",
                "needs_date": True,
                "needs_text": True,
                "text_label": "Office tab name (exact match)",
                "help": "Just refill ONE office's tab for any week. Pick the WE Sunday + type the office tab name.",
                "module": "automations.recruiting_report.run",
                "args_fn": lambda d, name: ["--week", (d - dt.timedelta(days=7)).isoformat(), "--only", name],
            },
        ],
    },
    {
        "id": "recruiting-carlos",
        # LAST STEP = the Focus Report Fixer (Mondays 18:00, Lucy 4): a gate
        # behind the fill, not a card of its own (Eve 2026-10-19).
        "phases": ["recruiting-carlos", "focus-report-fixer"],
        "name": "Carlos 1on1s - Focus Report",
        "creator": "Megan",
        "emoji": "📊",
        "color": "#A78BFA",
        "category": "🎯 Recruiting",
        "description": "Pulls B2B funnel + OPT metrics from ApplicantStream + Tableau, fills Carlos's 27-ICD focus-report Sheet.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Recruiting pull (APPS / Total Applies / Retention / "
            "1st & 2nd Booked / etc.) from AppStream\n"
            "**•** OPT metrics (Active Headcount, Sales by product, "
            "AVG Apps, Scorecard Ranking, etc.) from Tableau\n"
            "**•** Cancel Rate, Activation %, Churn buckets, Penetration "
            "Rate, Direct Deposit, Personal Production from Tableau\n\n"
            "WHEN IT RUNS\n"
            "**Mondays.** Each run fills the just-ended week's column "
            "(WE Sunday).\n\n"
            "TO ADD AN ICD\n"
            "**1.**  Add a tab named the ICD's exact AppStream name.\n"
            "**2.**  Make sure the **CarlosNLR** AppStream login (Lucy 2) can "
            "see that ICD.\n"
            "✅  Next run auto-fills the new tab.\n\n"
            "IF DATA IS MISSING\n"
            "Cells marked **'No Data In Tableau'** mean the ICD is too "
            "new for that time window (e.g. 60/90/120-day churn). Cells "
            "marked **'No Access'** mean the Tableau session doesn't have "
            "permission to that ICD's data."
        ),
        "sheet_url": CARLOS_SHEET_URL,
        "assignees": ["Lucy 2"],
        "schedule": {
            "frequency": "weekly",
            "weekdays": [0],  # Monday
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 15,
        },
        # Fully unattended via patchright (Lucy Reports AppStream + ownerville
        # Tableau) — no pre-flight clicks. Empty list hides the section.
        "checklist": [],
        "post_run": {
            "message_success": "✅ Carlos report run complete — Recruiting pull + 6 Tableau OPT views + Personal Production all filled across 27 ICD tabs.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        # CAPTAINSHIP=Carlos switches the shared recruiting_report module
        # to Carlos's sheet/master tab/template/mapping file at import time.
        "env": {"CAPTAINSHIP": "Carlos"},
        "actions": [
            {
                "label": "Run This Week",
                "icon": "▶",
                "primary": True,
                "help": "ONE run: recruiting pull + all 7 Carlos B2B OPT views.",
                # Chains recruiting (--no-opt) + each opt_phase_carlos B2B view
                # as its own subprocess (carlos_opt_all), so one bad view can't
                # abort the rest. The shared ATT opt_phase is NOT used — Carlos's
                # B2B owners aren't in those views (glitch 2026-06-01).
                "module": "automations.recruiting_report.carlos_opt_all",
                "args_fn": lambda: ["--week", _last_completed_we_sunday().isoformat()],
            },
            {
                "label": "Run a Specific Past Week",
                "icon": "📆",
                "needs_date": True,
                "help": "Pick a WE Sunday to fill",
                "module": "automations.recruiting_report.run",
                "args_fn": lambda d: ["--week", (d - dt.timedelta(days=7)).isoformat(), "--no-opt"],
            },
            {
                "label": "Run for One ICD (pick a week)",
                "icon": "🎯",
                "needs_date": True,
                "needs_text": True,
                "text_label": "ICD tab name (exact match)",
                "help": "Just refill ONE ICD's tab for any week.",
                "module": "automations.recruiting_report.run",
                "args_fn": lambda d, name: ["--week", (d - dt.timedelta(days=7)).isoformat(), "--only", name, "--no-opt"],
            },
        ],
    },
    {
        "id": "recruiting-alphalete-org",
        # LAST STEP = the Focus Report Fixer (Mondays 18:00, Lucy 4): a gate
        # behind the fill, not a card of its own (Eve 2026-10-19).
        "phases": ["recruiting-alphalete-org", "focus-report-fixer"],
        "name": "Alphalete Org 1on1s - Focus Report",
        "creator": "Megan",
        "emoji": "🌐",
        "color": "#10B981",
        "category": "🎯 Recruiting",
        "description": "Pulls recruiting + OPT metrics for the "
                       "rep-per-campaign tabs on the Alphalete Org sheet "
                       "(NDS / B2B / BOX / Retail / JE / Frontier).",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Recruiting pull (APPS / Total Applies / Retention / "
            "1st & 2nd Booked / etc.) from AppStream for every visible "
            "rep tab.\n"
            "**•** OPT / Personal Production from Tableau — the campaign "
            "OPT views (NDS / B2B / BOX / JE / Retail) plus Personal "
            "Production, for every rep tab.\n"
            "**•** Financial section — handled by the weekly Financial "
            "Pull card, which distributes uploaded workbooks to every "
            "matched ICD on this sheet too.\n\n"
            "WHEN IT RUNS\n"
            "**Mondays.** Each run fills the just-ended week's column.\n\n"
            "TO ADD A NEW REP\n"
            "**1.**  Create a tab named with the rep's exact AppStream "
            "name + ` - <CAMPAIGN>` suffix.\n"
            "**2.**  The campaign suffix tells the runner which template "
            "to clone (NDS Template / B2B Template).\n"
            "✅  Next run auto-fills the new tab.\n\n"
            "WHEN A REP RETIRES\n"
            "Just **hide the tab** in the Sheet. Runner auto-skips "
            "hidden tabs — no mapping edit needed."
        ),
        # Deep-links to this report's tab (same workbook as
        # ALPHALETE_ORG_SHEET_URL; inline so the shared constant / other cards
        # keep their own link).
        "sheet_url": ALPHALETE_ORG_SHEET_URL + "?gid=700355042#gid=700355042",
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "weekly",
            "weekdays": [0],  # Monday
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 45,
        },
        # Fully unattended via patchright (Lucy Reports AppStream + ownerville
        # Tableau) — no pre-flight clicks. Empty list hides the section.
        "checklist": [],
        "post_run": {
            "message_success": "✅ Alphalete Org run complete — recruiting + all "
                               "OPT (NDS, BOX, JE, B2B, Retail) ran. Check the "
                               "per-step summary at the bottom of the log: any "
                               "step marked ❌ can be re-run from its own button. "
                               "Financial section is handled by the weekly "
                               "Financial Pull card.",
            "message_failed":  "❌ Run failed. Check the log above, fix the "
                               "issue, then run again.",
        },
        # CAPTAINSHIP=Alphalete-Org switches the shared recruiting_report
        # module to the Alphalete Org sheet/mapping at import time.
        "env": {"CAPTAINSHIP": "Alphalete-Org"},
        "actions": [
            {
                "label": "Run This Week",
                "icon": "▶",
                "primary": True,
                "help": "ONE run: recruiting pull + all OPT (NDS, BOX, JE, B2B, "
                        "Retail) for the current week. Needs Report Chrome open + "
                        "logged into AppStream + ownerville.",
                # Chains recruiting (--no-opt) + every OPT module in sequence via
                # opt_all (Megan 2026-05-25: "chain them"). Each step is an
                # isolated subprocess so one failure can't abort the rest; the
                # OPT modules auto-target the current week, so only the
                # recruiting step needs --week.
                "module": "automations.alphalete_org_report.opt_all",
                "args_fn": lambda: ["--week", _last_completed_we_sunday().isoformat()],
            },
            {
                # Retail OPT - fills BOTH ICD sections on Boaktear's tab
                # (Akib = Boaktear Chowdhury + MJ = Amjad Malhas) plus the
                # shared Costco section. Pulls fresh from CHURNRATES/RETAILPULL,
                # SARAPLUSSALESSUMMARY, ABPCONVERSIONS, RETAILSALESSUMMARYBYCLUB.
                "label": "Run Retail OPT",
                "icon": "🛒",
                "help": "Fills the Retail OPT block on Boaktear's tab for BOTH "
                        "Akib + MJ sections: churn %, Next Up %, Extra/Premium "
                        "%, ABP %, Costco store wireless lines, Internet, and "
                        "Total New Lines. Needs the Reporting Chrome open.",
                "module": "automations.alphalete_org_report.opt_retail",
                "args_fn": lambda: [],
            },
            {
                # BOX OPT - fully automated (Tableau B2B BOX Energy daily
                # tracker, no email/upload needed), so it runs as part of
                # this report. Fills every ' - BOX' tab on each run.
                "label": "Run BOX OPT",
                "icon": "🔋",
                "help": "Fills the BOX OPT block on every ' - BOX' tab: "
                        "Active Selling Heads, Total Box CX's, AVG Kwh per "
                        "CX, AVG Sales per Leader, the shared National AVGs, "
                        "and Accepted %. Pulls fresh from the B2B BOX Energy "
                        "daily tracker (current week).",
                "module": "automations.alphalete_org_report.opt_box",
                "args_fn": lambda: [],
            },
            {
                # NDS OPT - fully automated (Tableau via patchright, no manual
                # Chrome). Fills every ' - NDS' tab's OPT block + rep chart.
                "label": "Run NDS OPT",
                "icon": "📡",
                "help": "Fills the NDS OPT block on every ' - NDS' tab: Active "
                        "Selling Heads, New Lines, AVG Apps/Headcount, Scorecard "
                        "Ranking, churn, Activation %, Cancel Rate, Total Leads, "
                        "Direct Deposit, Next Up/Extra %, plus the rep chart.",
                "module": "automations.alphalete_org_report.opt_nds",
                "args_fn": lambda: [],
            },
            {
                # JE OPT - fully automated (Tableau via patchright). Fills the
                # ' - JE' tab(s): per-store sales, totals, conversion, DD.
                "label": "Run JE OPT",
                "icon": "⚡",
                "help": "Fills the JE OPT block on every ' - JE' tab: per-store "
                        "sales, Total Sales, Store Count, AVG/Store, Conversion, "
                        "Personal Production, Direct Deposit.",
                "module": "automations.alphalete_org_report.opt_je",
                "args_fn": lambda: [],
            },
            {
                # B2B OPT - fully automated (ATTTRACKER-B2B via patchright).
                # Fills the ' - B2B' tab, mapping every metric by label.
                "label": "Run B2B OPT",
                "icon": "🏢",
                "help": "Fills the B2B OPT block on every ' - B2B' tab: rep "
                        "count, new internets/voice/wireless/new lines, total "
                        "apps + AVGs, scorecard ranking, cancel/activation/churn "
                        "rates, penetration, Direct Deposit.",
                "module": "automations.alphalete_org_report.opt_b2b",
                "args_fn": lambda: [],
            },
            {
                "label": "Run a Specific Past Week",
                "icon": "📆",
                "needs_date": True,
                "help": "Pick a WE Sunday to fill.",
                "module": "automations.recruiting_report.run",
                "args_fn": lambda d: ["--week", (d - dt.timedelta(days=7)).isoformat(),
                                      "--no-opt"],
            },
            {
                "label": "Run for One Rep (pick a week)",
                "icon": "🎯",
                "needs_date": True,
                "needs_text": True,
                "text_label": "Rep tab name (exact match, incl. campaign suffix)",
                "help": "Just refill ONE rep's tab for any week.",
                "module": "automations.recruiting_report.run",
                "args_fn": lambda d, name: ["--week", (d - dt.timedelta(days=7)).isoformat(),
                                            "--only", name, "--no-opt"],
            },
        ],
    },
    {
        # NDS Program - Focus Report (Rafael 2026-09-22, #l10-alphalete): the
        # fiber-style focus report for the whole NDS PROGRAM — a tab per owner
        # in the NDS tracker, not just the org's ten. Runs Mondays as
        # nds_program_focus_all (registry) on Lucy 3.
        "id": "nds-program-focus",
        # LAST STEP = the Focus Report Fixer (Mondays 18:00, Lucy 4): a gate
        # behind the fill, not a card of its own (Eve 2026-10-19).
        "phases": ["nds-program-focus", "focus-report-fixer"],
        "name": "NDS Program - Focus Report",
        "creator": "Eve",
        "emoji": "\U0001F4E1",
        "color": "#8B5CF6",
        "category": "\U0001F3AF Recruiting",
        "description": "Recruiting + OPT for every owner in the NDS tracker — "
                       "the org's and the ones outside it.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Recruiting pull from AppStream (APPS / Total Applies / "
            "Retention / 1st & 2nd Booked / New Starts) for the owners whose "
            "office we can open.\n"
            "**•** OPT from Tableau: headcount, ranking, churn, "
            "activation, leads, personal production, direct deposit, and the "
            "rep production box at the bottom of each tab.\n\n"
            "WHEN IT RUNS\n"
            "**Mondays, in the 4 AM flow.** Each run fills the week that just "
            "ended.\n\n"
            "WHY MONDAY AND NOT ANY OTHER DAY\n"
            "The NDS tracker has no week filter — it always shows the week in "
            "progress. Monday morning is the only time that week is the one "
            "that just closed. A midweek run writes this week's numbers under "
            "last week's column.\n\n"
            "WHAT STAYS BLANK, AND WHY\n"
            "**•** 24 owners have no office we can open in AppStream, so "
            "their recruiting rows stay empty and the tab says "
            "'No access to this office' — Rafael asked us NOT to request "
            "access.\n"
            "**•** Sara Plus only carries our own org (14 of the 47), so "
            "for the owners outside it the sales rows come from the NDS "
            "tracker instead, and the log says so on every such cell."
        ),
        "sheet_url": NDS_PROGRAM_SHEET_URL,
        "assignees": ["Lucy 3"],
        "schedule": {
            "frequency": "weekly",
            "weekdays": [0],  # Monday
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 40,
        },
        # Unattended via patchright (AppStream + Tableau). Empty list hides it.
        "checklist": [],
        "post_run": {
            "message_success": "✅ NDS Program run complete — recruiting + "
                               "OPT. The owners with no AppStream office keep "
                               "their 'No access to this office' note; that is "
                               "expected, not a failure.",
            "message_failed":  "❌ Run failed. Check the log above, fix the "
                               "issue, then run again.",
        },
        "actions": [
            {
                "label": "Run This Week",
                "icon": "▶",
                "primary": True,
                "help": "ONE run: AppStream recruiting + the NDS OPT fill for "
                        "the week that just ended. Run it on a MONDAY — the "
                        "tracker has no week filter.",
                "module": "automations.recruiting_report.nds_program_all",
                "args_fn": lambda: [],
            },
            {
                "label": "Run OPT only",
                "icon": "\U0001F4CA",
                "help": "Skip AppStream and refill just the Tableau metrics on "
                        "every tab.",
                "module": "automations.alphalete_org_report.opt_nds",
                "args_fn": lambda: ["--sheet-id", NDS_PROGRAM_SHEET_ID],
            },
            {
                "label": "Run for One Owner",
                "icon": "\U0001F3AF",
                "needs_text": True,
                "text_label": "Owner name (as the tab spells it)",
                "help": "Refill one owner's OPT block.",
                "module": "automations.alphalete_org_report.opt_nds",
                "args_fn": lambda name: ["--sheet-id", NDS_PROGRAM_SHEET_ID,
                                         "--only", name],
            },
            {
                # AppStream IS week-filterable, so this one is safe any day —
                # unlike the Tableau half.
                "label": "Recruiting only (pick a week)",
                "icon": "\U0001F5D3",
                "needs_date": True,
                "help": "Pick a WE Sunday and refill only the AppStream "
                        "recruiting rows.",
                "module": "automations.recruiting_report.run",
                "args_fn": lambda d: ["--week", d.isoformat(), "--no-opt"],
                "env": {"CAPTAINSHIP": "NDS-Program"},
            },
        ],
    },
    # On the scheduler (focus_first_to_second, Lucy 2, Mondays).
    {
        "id": "focus-first-to-second",
        "name": "Recruiting 1st to 2nd Data – Focus Report",
        "creator": "Megan & Claude",
        "emoji": "🎯",
        "color": "#8E7CC3",
        "category": "🎯 Recruiting",
        "assignees": ["Lucy 2"],
        "run_machine": "Lucy 2",
        "run_rerun_id": "focus_first_to_second",
        "sheet_url": SHEET_URL,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [0],   # Monday
            "estimated_minutes": 3,
        },
        "description": (
            "Every Monday, fills the **Recruiting 1st to 2nd Data** block on "
            "each owner's ATT Program - Focus Report tab, for the owners we do "
            "interviews for."
        ),
        "breakdown": (
            "WHAT IT FILLS\n"
            "**•** Qualified, Disqualified, Declined, Answered, Booked and Not "
            "Contacted, each with its retention %.\n"
            "**•** Sits right under NOTES on the owner's tab, one column per "
            "week.\n\n"
            "WHO GETS IT\n"
            "**•** Owners with a tab there and an interview by our team in the "
            "last 14 days. A new owner is added automatically.\n"
            "**•** Raf's own block is in All in One Local Office - Raf.\n\n"
            "WHERE THE NUMBERS COME FROM\n"
            "**•** ARS Interview Tracker - data → Interviews tab → office → "
            "Date 1st Rd, Monday to Saturday.\n"
            "**•** Earlier weeks refresh too, so a late correction in the "
            "tracker shows up the next Monday."
        ),
        "post_run": {
            "message_success": "✅ 1st to 2nd data filled on every owner's tab.",
            "message_failed": "❌ Some tabs didn't fill — see the log above.",
        },
    },
    {
        "id": "org-active-headcount",
        "name": "Active Headcount Alphalete Org Board",
        "creator": "Eve",
        "emoji": "\U0001F465",
        "color": "#4C9AFF",
        "category": "\U0001F4CA Metrics",
        "description": (
            "Fills this week's ACTIVE HEADCOUNT for all six campaigns on the "
            "'Active Headcout Alphalete Org Board' tab \u2014 the same Rep Count "
            "the focus reports use \u2014 then rolls the week columns and sorts "
            "each box high\u2192low."
        ),
        "breakdown": (
            "WHAT IT DOES\n"
            "**\u2022** Rolls the week: 'This Week' freezes into the history and "
            "the live column is cleared.\n"
            "**\u2022** Fills each ICD's **active headcount** per campaign, from "
            "the SAME Tableau views the focus reports read.\n"
            "**\u2022** Sorts every box high\u2192low, each ICD's history "
            "travelling with them.\n\n"
            "WHERE EACH NUMBER COMES FROM\n"
            "**\u2022** ATT Fiber / B2B \u2014 `Rep Count` off the ATT and B2B "
            "one-pagers.\n"
            "**\u2022** ATT NDS \u2014 `Rep Count` off TT-LineN/P Detail.\n"
            "**\u2022** BOX \u2014 `Total Rep Count` off the Box **Daily** "
            "Tracker, with the week pinned.\n"
            "**\u2022** Retail NL/Internet \u2014 distinct reps with a sale "
            "(SARA).\n"
            "**\u2022** Retail JE \u2014 `Productive Rep Count`.\n\n"
            "WHEN IT RUNS\n"
            "**Mondays, after the focus reports.** It reads their crosstabs, so "
            "running after them costs no extra Tableau downloads.\n\n"
            "IF A CAMPAIGN'S SOURCE IS DOWN\n"
            "That box is left **untouched, not zeroed**, and the run says so. "
            "The other five still fill \u2014 re-run once the view is back.\n\n"
            "WEEKS THAT CANNOT BE PULLED\n"
            "NDS and B2B cannot be asked about a past week. To backfill one, send "
            "the tracker screenshot; it goes in via "
            "`python -m automations.org_active_headcount.tracker_fill`."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E/edit"
                      "?gid=1937067034#gid=1937067034"),
        "assignees": ["Lucy 3"],
        # Same machine as `alphalete_org_focus`, whose crosstabs this reads.
        "run_machine": "Lucy 3",
        "run_rerun_id": "org_active_headcount",
        "self_scheduled": False,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [0],  # Monday
            "time": "after the focus reports",
            "estimated_minutes": 10,
        },
        "checklist": [],
        "post_run": {
            "message_success": (
                "\u2705 Active Headcount done \u2014 week rolled, all six "
                "campaigns filled, boxes sorted. Check the log for any ICD its "
                "source did not carry."
            ),
            "message_failed": (
                "\u274c Run failed. Check the log above, fix the issue, then run "
                "again."
            ),
        },
        "actions": [
            {
                "label": "Run This Week",
                "icon": "\u25b6",
                "primary": True,
                "help": ("Rolls the week, fills all six campaigns from Tableau, "
                         "then sorts each box."),
                "module": "automations.org_active_headcount.run",
                "args_fn": lambda: ["--apply"],
            },
            {
                "label": "Refill (no roll)",
                "icon": "\u21bb",
                "primary": False,
                "help": ("Re-reads the crosstabs already on disk and refreshes "
                         "THIS week's column. No browser and no roll \u2014 for "
                         "fixing one campaign that failed."),
                "module": "automations.org_active_headcount.run",
                "args_fn": lambda: ["--apply", "--skip-roll", "--skip-download"],
            },
        ],
    },
    {
        "id": "org-active-headcount-daily",
        "name": "Org Active Headcount - Daily",
        "creator": "Eve",
        "emoji": "\U0001F4C8",
        "color": "#4C9AFF",
        "category": "\U0001F4CA Metrics",
        "description": (
            "Every morning, after the Country Trackers post, fills YESTERDAY's "
            "headcount for every owner on the 'Org Active Headcount' tab. "
            "On Tuesday it first rolls the week, like the ORG Sales Board."
        ),
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Fills yesterday's column of the daily breakdown, one number "
            "per owner.\n"
            "**•** On **Tuesday** it rolls the week first (history row, Last / "
            "Previous Week, delta box) and then fills Monday.\n\n"
            "WHERE EACH NUMBER COMES FROM\n"
            "**•** Fiber / NDS / B2B / BOX — `Rep Count` off the Country "
            "Tracker Lucy posts that morning (it shows the day before).\n"
            "**•** Retail NL — reps in SARA, the focus report's count.\n"
            "**•** JE — `Productive Rep Count`.\n\n"
            "RULES\n"
            "**•** A day that could not be read shows **-**, never 0.\n"
            "**•** It only writes EMPTY cells — anything typed by hand "
            "stays.\n"
            "**•** The week total is the LAST day with a number, not a sum."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E/edit"
                      "?gid=2128728532#gid=2128728532"),
        "assignees": ["Lucy 1"],
        # Lucy 1's Slack token is the one that can download the tracker PNGs.
        "run_machine": "Lucy 1",
        "run_rerun_id": "org_active_headcount_daily",
        "self_scheduled": False,
        "schedule": {
            "frequency": "daily",
            "weekdays": [0, 1, 2, 3, 4, 5, 6],
            "time": "after the morning Country Trackers",
            "estimated_minutes": 15,
        },
        "checklist": [],
        "post_run": {
            "message_success": (
                "✅ Daily headcount done — yesterday filled (and the week "
                "rolled if it was Tuesday). Any '-' is a day that could not be read."
            ),
            "message_failed": (
                "❌ Run failed. Check the log above, fix the issue, then run "
                "again."
            ),
        },
        "actions": [
            {
                "label": "Fill Yesterday",
                "icon": "▶",
                "primary": True,
                "help": ("Rolls the week if it is due, then fills every empty day "
                         "that already happened."),
                "module": "automations.org_active_headcount.daily",
                "args_fn": lambda: ["--apply"],
            },
            {
                "label": "Preview (no writes)",
                "icon": "\U0001F441",
                "primary": False,
                "help": "Shows what it WOULD roll and fill, writes nothing.",
                "module": "automations.org_active_headcount.daily",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "raf-captainship-bonus",
        "name": "Raf Captainship Bonus",
        "creator": "Maud",
        "emoji": "💰",
        "color": "#E8612A",
        "category": "📊 Metrics",
        "description": "Adds this week's column to the 'Captainship Bonuses' tab of the Alphalete Org/Captainship Reports sheet — each rep's Total Activations + the team New Internet 60-day churn % and activation % from Tableau, recomputes Money Made, re-points the chart, and DMs the PDF to Raf, Dylan + Maud on Slack as Lucy.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Inserts a fresh leftmost week column (this past Sunday, "
            "e.g. `WE 7.5`).\n"
            "**•** Fills each **active** rep's **Total Activations** for Raf's "
            "team, plus the team **60-day churn %** and **activation %** "
            "(Rolling 4 Weeks).\n"
            "**•** Auto-syncs the roster: **adds** a row for a new rep and "
            "**hides** one who left the team.\n"
            "**•** DMs **Raf Captainship WE <date>.pdf** (4 weeks + chart) "
            "to Raf, Dylan + Maud on Slack.\n\n"
            "WHEN IT RUNS\n"
            "**Tuesdays.** Each run fills the just-ended week. Re-running the "
            "same week refreshes in place (no duplicate column)."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E/edit?gid=450789281#gid=450789281"),
        "assignees": ["Lucy 1"],
        # Runs in Lucy 1's Tuesday 4am orchestrator flow, readiness-gated on the
        # CaptainsBonus week (grand activations > 0) with a 10am fail-open floor
        # so it's never later than its old send time (Megan 2026-07-28).
        "schedule": {
            "frequency": "weekly",
            "weekdays": [1],  # Tuesday
            "time": "4 AM flow (out by 10am)",
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Raf Captainship Bonus done — column filled, roster synced, Money Made recomputed, chart re-pointed, PDF DM'd to Raf, Dylan + Maud on Slack.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run This Week",
                "icon": "▶",
                "primary": True,
                "help": "Fills the most recent WE Sunday column from Tableau, syncs the roster, and DMs the PDF to Raf, Dylan + Maud on Slack (idempotent — refreshes if it already exists).",
                "module": "automations.raf_captainship_bonus.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "stf-field-check",
        "name": "STF Field Check",
        "creator": "Raf",
        "emoji": "🚫",
        "color": "#F59E0B",
        # 📊 Metrics (not Ops): Ops-category cards are routed to the OPS
        # section regardless of self_scheduled, which kept this out of
        # ⏰ TIME SET REPORTS. It's a Sales Board data report, so Metrics
        # is both the right home and puts it in the 11 PM timed lineup.
        "category": "📊 Metrics",
        "description": "For the current day, finds the reps marked STF (Straight To Field) on the Sales Board and checks their ownerville Time Tracker knocks. Anyone who worked under 3 hours — or never showed — is switched from STF to X, so Raf's count of reps actually in the field stays honest.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Opens the current week's **Sales Board WE** tab and finds "
            "every rep whose day status reads **STF**.\n"
            "**•** Pulls that same day's **Time Tracker** (ownerville, Raf's "
            "view) and reads each rep's **First Knock** and **Last Knock**.\n"
            "**•** Worked time = Last Knock − First Knock. If it's **under "
            "3 hours** (or the rep has **no knocks** — never showed), the cell "
            "is changed from **STF** to **X**.\n"
            "**•** Only ever overwrites a cell that still says STF, and if a "
            "rep can't be found in Time Tracker it flags the closest name so a "
            "spelling miss can't wrongly mark someone X.\n\n"
            "WHEN IT RUNS\n"
            "**Every night at 11:00pm CST** for that day — late enough that "
            "reps are out of the field and the knocks are final, but before "
            "the 4am board post."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1MC9pfKryQrRtcMthUBL2hOciDCaa83U059pz0N2CmHc/edit"),
        "assignees": ["Lucy 1"],
        # The Time Tracker scrape uses the mini's ownerville sign-in and its
        # session lock. So a Hub
        # "play" from ANY machine routes the run to Lucy 1 via the mini-control
        # queue (run_rerun_id = the schedule_config id `rerun` resolves there),
        # instead of spawning a laptop-local scrape.
        "run_machine": "Lucy 1",
        "run_rerun_id": "stf_field_check",
        # Self-running nightly launchd job on Lucy 1 (11pm CST), not the 4am
        # batch — show the run time on the tile and keep it out of the
        # "due today / not completed" tallies.
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            "time": "11:00 PM",
            "estimated_minutes": 3,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ STF Field Check done — any STF rep who worked under 3 hours (or never showed) was switched to X on the board.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Now",
                "icon": "▶",
                "primary": True,
                "help": "For today: flips STF→X on the Sales Board for any rep who worked under 3 hours or never showed. Writes to the board.",
                "module": "automations.stf_field_check.run",
                "args_fn": lambda: ["--write"],
            },
        ],
    },
    {
        "id": "daily-focus",
        "name": "Daily Recruiting Focus",
        "creator": "Megan",
        "emoji": "☀️",
        "color": "#4ECDC4",
        "category": "🎯 Recruiting",
        "description": "Per-ICD daily breakdown (Mon–Fri current week, last week, plus next-week scheduled) for every captainship tab. Fills at 4 AM, refills at 6:30 PM, then posts each enrolled office its own board at 7 PM local.",
        "breakdown": (
            "WHAT IT DOES\n"
            "A day-by-day breakdown (Mon-Fri) of the recruiting numbers "
            "for **every ICD across all captainship tabs** — current "
            "week and last week, side by side. One run fills every tab.\n\n"
            "SLACK DMs\n"
            "After each captainship tab is filled, its screenshot is DM'd "
            "(as Lucy) to that captainship's private group DM — one image per "
            "3 owners, captioned *M/D/YY Daily Recruiting Focus Report*:\n"
            "• **Colten Wright** → Colten, Eveliz Wright, Valeria Zavala.\n"
            "• **Jairo Ruiz** → Jairo, Colten Wright, Analay Ruiz.\n"
            "The **Carlos** DM (Carlos, Elena, Valeria, Evelyn, Maud) was "
            "retired 9/4/26 at Carlos's request — his tab still fills, it just "
            "isn't DM'd to anyone.\n"
            "A Slack hiccup on one tab is logged but never fails the run or "
            "blocks the other tabs' DMs.\n\n"
            "TWO FILLS A DAY \u2014 4 AM AND 6:30 PM\n"
            "The 4 AM pass can only ever finalise YESTERDAY: at 4 AM today's "
            "column is still empty. So the same fill runs again at **6:30 PM**, "
            "once the day's interviews are done, and the evening pass is what "
            "makes the current day complete. Raf caught this on a Friday "
            "afternoon \u2014 his Friday column was still zeros.\n"
            "The evening pass runs with **--no-slack**: without it the group DMs "
            "above would go out a second time every night.\n\n"
            "7 PM OFFICE POST (phase 2)\n"
            "At **7 PM in each office's OWN local time**, Mon-Fri, Lucy starts a "
            "dated *Daily Focus Report* thread in that office's channel and "
            "replies with that office's board \u2014 Current Week beside Last "
            "Week. The image is an exact-sheet export (Google renders it), not a "
            "redraw, so it carries the sheet's real borders and headers.\n"
            "\u2022 **Rafael Hidalgo** \u2192 #rafs-office-recruiting-11280.\n"
            "Other offices are added as a row in "
            "`automations/daily_focus_post/roster.py` \u2014 no code change. An "
            "office posts its OWN section, not its captain's whole tab.\n\n"
            "WEEKEND ROLLOVER\n"
            "Per Raf's rule, weekend numbers fold into the adjacent weekday:\n"
            "• **Sunday → Monday** (Sun + Mon counts combined into Mon's cell).\n"
            "• **Saturday → Friday** (Fri + Sat counts combined into Fri's cell).\n"
            "Tue/Wed/Thu pass through unchanged. Percentages get recomputed "
            "from the combined counts.\n\n"
            "COLUMN V IS THE LIST — ADD / REMOVE / REORDER\n"
            "The names in **column V** are the source of truth. Each run:\n"
            "• **Adds** a section for any name newly in col V (needs "
            "**Lucy Reports** AppStream access + an exact-match name).\n"
            "• **Deletes** the section for any name removed from col V.\n"
            "• **Reorders** the sections to match col V's order.\n\n"
            "IF SOMETHING MISSES\n"
            "If an ICD can't be pulled or a Slack DM doesn't send, the gap is "
            "posted to **#claudecorrections-and-requests** so it's caught."
        ),
        # TWO PHASES. Phase 1 is the fill (which runs TWICE a day, 4 AM and
        # 6:30 PM — both passes write the SAME 'daily-focus' manifest, so they
        # are one phase, not two). Phase 2 is the 7 PM per-office Slack post,
        # which writes its own id. Phase ids are MANIFEST ids, not
        # schedule_config keys. [[reference_hub_card_rendering_rules]]
        "phases": ["daily-focus", "daily-focus-post"],
        "sheet_url": DAILY_FOCUS_SHEET_URL,
        "assignees": ["Lucy 1"],
        "schedule": {
            # Weekly with weekdays [0..4] = Mon–Fri. (frequency 'daily' would
            # short-circuit and ignore the weekdays filter, so it'd appear
            # 7 days a week on the calendar.)
            "frequency": "weekly",
            "weekdays": [0, 1, 2, 3, 4],  # Mon–Fri (Megan 2026-06-07)
            # 4 AM fill -> 6:30 PM refill -> 7 PM office posts (Megan 2026-08-30).
            "time": "4 AM flow, refill 6:30 PM, posts 7 PM",
            "estimated_minutes": 10,
        },
        # Fully unattended via patchright (Lucy Reports AppStream) — no pre-flight
        # clicks. Empty list hides the section.
        "checklist": [],
        "post_run": {
            "message_success": "✅ Daily Focus run complete — every captainship tab is filled. Any ICD that couldn't be pulled (the Lucy Reports login has no AppStream access to it yet) is listed below.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
            "again_label": "🔁 Retry the skipped ICDs",
            "again_action": {
                "label": "Retry skipped ICDs",
                "module": "automations.recruiting_report.daily_focus",
                "args_fn": lambda: ["--retry-inaccessible"],
            },
            "again_state_file": "output/daily_focus_state.json",
            "again_state_key": "inaccessible",
            "again_empty_message": "✅ All ICDs pulled — nothing to retry.",
        },
        "actions": [
            {
                "label": "Run Daily Focus",
                "icon": "▶",
                "primary": True,
                "help": "Fills today's daily focus report for every ICD across all captainship tabs.",
                "module": "automations.recruiting_report.daily_focus",
                "args_fn": lambda: [],
            },
            {
                "label": "Run for One ICD",
                "icon": "🎯",
                "needs_text": True,
                "text_label": "ICD name (as it appears in col V)",
                "help": "Just refill one ICD's section — handy after a typo fix or partial run",
                "module": "automations.recruiting_report.daily_focus",
                "args_fn": lambda name: ["--only", name],
            },
        ],
    },
    {
        "id": "financial-pull",
        "name": "Financial Report",
        "creator": "Megan",
        "emoji": "💰",
        "color": "#34D399",
        "category": "🎯 Recruiting",
        "description": "Parses the emailed FINANCIAL SUMMARY workbooks "
                       "(plus the German + Coel files) and fills the "
                       "financial section across every matched ICD tab on "
                       "the ATT Program, Carlos 1on1s, and Alphalete Org "
                       "1on1s focus reports.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Reads the financial workbooks emailed each week and writes "
            "them into the latest 4 week columns on every matched ICD.\n\n"
            "WHEN IT RUNS\n"
            "Auto-runs Thursday mornings on the mac mini scheduler — it "
            "pulls this week's FINANCIAL SUMMARY workbooks straight from the "
            "reporting inbox (all senders) and fills, no upload needed. The "
            "manual upload button below stays as a fallback for a re-run.\n\n"
            "IF AN ICD ISN'T IN THIS UPLOAD\n"
            "Their tab is **left untouched** — whatever was filled by a "
            "previous run stays put. When you later upload a file that "
            "DOES include that ICD, the cells fill in then. (So you can "
            "safely upload partial / incremental sets of files any day.) "
            "Raf Hidalgo is permanently skipped (his financials live in "
            "a separate report)."
        ),
        "sheet_url": SHEET_URL,
        # The financial pull writes to three different focus reports. Listed
        # here so the card surfaces all three destinations, not just the
        # primary 'Open Sheet' link (which is the ATT Program one).
        "target_sheets": [
            {"name": "ATT Program - Focus Report",          "url": SHEET_URL},
            {"name": "Carlos 1on1s - Focus Report",         "url": CARLOS_SHEET_URL},
            {"name": "Alphalete Org 1on1s - Focus Reports", "url": ALPHALETE_ORG_SHEET_URL},
        ],
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "weekly",
            "weekdays": [3],   # Thursday — 2026-07-01: cut over to auto
                                # email-ingest. All 3 senders land by Wed
                                # midday, so Thursday's 4am run has the full
                                # week with a day of buffer.
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 5,
        },
        "checklist": [
            {"text": "Upload financial .xlsx files received via email",
             "uploader": {
                 "target_dir": "automations/uploaded/financial",
                 "accept": [".xlsx"],
                 "multiple": True,
             }},
        ],
        "post_run": {
            "message_success": "✅ Financial section filled on every "
                               "matched ICD tab. Unmatched tabs were left "
                               "untouched (re-upload with their file later).",
            "message_failed": "❌ Run failed. Check the log above.",
        },
        "actions": [
            {
                "label": "Run Financial Pull",
                "icon": "▶",
                "primary": True,
                "help": "Pulls the Double Entry org summary (logs in on its "
                        "own) AND this week's emailed workbooks, then fills "
                        "the financial section. Double Entry wins where both "
                        "have an office; the books still cover the owners it "
                        "doesn't expose.",
                "module": "automations.financial_report.run",
                "args_fn": lambda: ["--web", "--email"],
            },
            {
                "label": "Fill from uploaded files only",
                "icon": "📄",
                "help": "Fallback: ignore Double Entry and the inbox, and "
                        "parse only the .xlsx files uploaded above.",
                "module": "automations.financial_report.run",
                "args_fn": lambda: [],
            },
        ],
    },
    # "Frontier OPT Data Pull" card REMOVED 2026-08-23 (Megan: "we no longer
    # use anything with frontier"). The Sunday 6pm LaunchAgent was uninstalled
    # and frontier_opt RETIRED in schedule_config the same day; the module
    # (alphalete_org_report.opt_frontier) is kept for history. Frontier
    # sections inside other reports come out in a separate pass.
    {
        "id": "leaders-call",
        "name": "Leader's Call - Weekly Recognition",
        "creator": "Claude",
        "emoji": "📣",
        "color": "#F59E0B",
        "category": "🎯 Recruiting",
        "self_scheduled": True,
        "description": "The Monday recognition build. 2pm pulls each campaign's "
                       "qualifying reps from Tableau (Fiber, NDS, B2B, BOX, Costco, "
                       "Revenue) into the Leader's Call tab. 7:30pm builds the "
                       "widescreen deck (campaigns + Revenue + the Leadership "
                       "Promotions finale) and posts it to #top-leaders-alphalete-org "
                       "+ #alphalete-gp-sales as Lucy, then counts down to the 9pm call "
                       "(8:45, 8:55, 9:00). "
                       "(The Monday reminder emails are their own card now — Promo "
                       "Reminder Email.)",
        "breakdown": (
            "WHAT IT DOES\n"
            "Fills the **Leader's Call** tab with the week's recognition "
            "names per campaign, each section sorted high-to-low:\n"
            "- **Fiber / NDS / B2B / BOX** — reps with **12+** apps\n"
            "- **Costco** — reps with **8+** (ATV+DTV+Internet+AIA+New/Port, "
            "no Up)\n"
            "- **Revenue over 2K** — reps at **$2,000+** (local-office owners)\n\n"
            "WHEN IT RUNS\n"
            "**Mondays.** Each campaign view's 'This Week' = the just-"
            "completed week, so the run recognizes the finished week.\n\n"
            "DELIVERY (two steps)\n"
            "1. **2:00pm** — pulls every Tableau campaign and writes the Leader's "
            "Call tab (no send).\n"
            "2. **7:30pm** — builds the widescreen deck (campaigns + Revenue + the "
            "Leadership Promotions finale, read from the recognition sheet with "
            "notes tidied up) and posts the PDF to **#top-leaders-alphalete-org** + "
            "**#alphalete-gp-sales** as Lucy. The tile goes **green** once the deck "
            "posts.\n"
            "3. **8:45, 8:55 + 9:00pm** — reminder posts with the Zoom link in the "
            "same two channels, for the 9pm call.\n\n"
            "The Monday reminder emails (11am / 4pm / 7:15pm) that nudge owners to "
            "fill the recognition sheet are their **own card now — Promo Reminder "
            "Email**."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E/edit?gid=1296972441#gid=1296972441"),
        "assignees": ["Lucy 1"],
        # Two-phase pill (Monday): the 2pm pull writes the tab and publishes
        # (1/2, amber), the 7:30pm deck post publishes the 2nd pass and greens it
        # (2/2). The 3 Monday reminder emails moved to their own card —
        # "Promo Reminder Email" (promo-reminder-email), split out 2026-08-02
        # (Megan) — so those are NOT phases of this card anymore.
        "daily_runs": {"0": 2},   # Mon: 2pm pull + 7:30pm deck post
        "schedule": {
            "frequency": "weekly",
            "weekdays": [0],   # Monday
            "time": "7:30 PM",               # final phase (sortable fallback)
            "time_label": "2 PM · 7:30 PM",  # both phase times shown on the tile
            "estimated_minutes": 8,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Done — check the log above. (2pm 'Pull "
                               "campaigns' writes the tab; 7:30pm 'Build + post "
                               "deck' posts to the channels as Lucy.)",
            "message_failed": "❌ Run failed. Check the log above, then re-run.",
        },
        "actions": [
            {
                "label": "Pull campaigns → tab",
                "icon": "▶",
                "primary": True,
                "help": "The 2pm step — pull every Tableau campaign and write the "
                        "Leader's Call tab. No PDF, nothing sent.",
                "module": "automations.leaders_call.run",
                "args_fn": lambda: ["--write", "--no-pdf"],
            },
            {
                "label": "Build + post deck",
                "icon": "📣",
                "help": "The 7:30pm step — rebuild the deck from the tab + the "
                        "latest promotions and post it to #top-leaders-alphalete-org "
                        "+ #alphalete-gp-sales as Lucy.",
                "module": "automations.leaders_call.run",
                "args_fn": lambda: ["--finalize"],
            },
            {
                "label": "Add promos → re-post to thread",
                "icon": "🔄",
                "help": "For last-minute promotions: pull the latest promos, rebuild "
                        "the deck, and re-post the updated PDF as a reply in today's "
                        "existing Leader's Call thread (not a new post).",
                "module": "automations.leaders_call.run",
                "args_fn": lambda: ["--repost"],
            },
        ],
    },
    {
        "id": "lobby-tv-promotions",
        "name": "Lobby TV Promotions",
        "creator": "Megan & Claude",
        "emoji": "📺",
        "color": "#C8A24A",
        "category": "📲 Ops",
        "assignees": ["Lucy 6"],
        "run_machine": "Lucy 6",
        "run_rerun_id": "lobby_tv_promotions",
        "self_scheduled": True,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [1],   # Tuesday
            "time": "6:45 AM",
            "estimated_minutes": 3,
        },
        "description": "Every Tuesday morning, puts the week's new promotions on the "
                       "lobby TV.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Reads the promotions owners entered on the **Alphalete Recognition** "
            "sheet on Monday and makes the \"This week's promotions\" video for the "
            "lobby TV.\n\n"
            "WHEN IT RUNS\n"
            "**Tuesday 6:45 AM** on Lucy 6, before the TV's videos start at 8:00.\n\n"
            "GOOD TO KNOW\n"
            "• Nobody entered a promotion? The screen comes off the TV until next week.\n"
            "• Promotions entered late: press **Update the TV now**."
        ),
        "checklist": [],
        "post_run": {
            "message_success": "✅ This week's promotions are on the lobby TV.",
            "message_failed": "❌ The promotions video wasn't made. Last week's was "
                              "taken off the TV.",
        },
        "actions": [
            {
                "label": "Update the TV now",
                "icon": "▶",
                "primary": True,
                "help": "Makes the video again from the sheet and puts it on the lobby TV.",
                "module": "automations.lobby_tv.promotions",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "promo-reminder-email",
        "name": "Promo Reminder Email",
        "creator": "Maud & Claude",
        "emoji": "📧",
        "color": "#0EA5E9",
        "category": "🎯 Recruiting",
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "owners_call_reminder",
        "self_scheduled": True,
        # Three Monday email sends (11am / 4pm / 7:15pm final) — daily_runs makes
        # the pill climb 1/3 → 2/3 → 3/3 green as they land (yellow→orange→teal→
        # green ramp). Split out of the Leader's Call card 2026-08-02 (Megan) so
        # the recognition-sheet nudges are their own thing, not folded into the
        # Monday deck flow.
        "daily_runs": {"0": 3},
        "schedule": {
            "frequency": "weekly",
            "weekdays": [0],   # Monday
            "time": "7:15 PM",   # final send; card sorts on its FIRST send (11 AM, from time_label)
            "time_label": "11 AM · 4 PM · 7:15 PM (final)",
            "estimated_minutes": 2,
        },
        "description": "Emails the owners/ICDs three Monday reminders — 11 AM, 4 PM, "
                       "and a 7:15 PM final call — to fill in their office promotions "
                       "on the recognition sheet before the Leader's Call. Sent from "
                       "the reporting Gmail to the 'Org. Call Invite' Contacts distro.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Each **Monday** it emails the owners/ICDs a reminder to fill in their "
            "office promotions on the **recognition sheet** before the Leader's "
            "Call.\n\n"
            "THE THREE SENDS (the pill climbs as each lands)\n"
            "1. **11:00 AM** — first reminder.\n"
            "2. **4:00 PM** — second reminder.\n"
            "3. **7:15 PM** — 🚨 final call, last chance before the 8pm call.\n\n"
            "WHO GETS IT\n"
            "The **'Org. Call Invite'** Google Contacts distro (Megan maintains it; "
            "membership changes are picked up each run). Sent from the reporting "
            "Gmail.\n\n"
            "WHEN IT RUNS\n"
            "**Monday only**, on its own LaunchAgent on Lucy 1 (the mini). The deck "
            "build itself is the separate **Leader's Call** card."
        ),
        "checklist": [],
        "post_run": {
            "message_success": "✅ Reminder emailed to the Org. Call Invite distro.",
            "message_failed": "❌ Send failed — check the log above (usually the "
                              "distro list or the Gmail app password).",
        },
        "actions": [
            {
                "label": "Send a reminder now",
                "icon": "▶",
                "primary": True,
                "help": "Emails the recognition-sheet reminder to the Org. Call "
                        "Invite distro now (7pm+ auto-uses the final-call wording).",
                "module": "automations.owners_call_reminder.run",
                "args_fn": lambda: ["--send"],
            },
            {
                "label": "Preview (writes .eml, sends nothing)",
                "icon": "👁",
                "help": "Builds the email to output/ without sending — safe anytime.",
                "module": "automations.owners_call_reminder.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "recognition-tab",
        "name": "Recognition Weekly Tab",
        "creator": "Claude",
        "emoji": "🗓️",
        "color": "#10B981",
        "category": "🎯 Recruiting",
        "self_scheduled": True,
        "description": "Each Sunday morning, creates that week's tab (a copy of the "
                       "LUCY TEMPLATE) in Maud's Alphalete Recognition sheet so ICDs "
                       "have a fresh place to log office promotions before the Monday "
                       "Leader's Call.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Duplicates the **LUCY TEMPLATE** tab into a new tab named for the "
            "week-ending Sunday (e.g. **7.26.26**) in the Alphalete Recognition "
            "sheet. Additive + idempotent — it only ADDS a tab; it never edits, "
            "clears, or deletes anything, and skips if the week's tab already "
            "exists.\n\n"
            "WHEN IT RUNS\n"
            "**Sundays 8:00am CST**."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1lgYjfpCwYbeeGAdx7FEyI9PIqFk-W57X7HaZ4nsuoFM/edit"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "weekly",
            "weekdays": [6],   # Sunday
            "time": "8:00 AM",
            "estimated_minutes": 1,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ This week's recognition tab is created — ICDs "
                               "can fill in their promotions.",
            "message_failed": "❌ Couldn't create the tab. Check the log above.",
        },
        "actions": [
            {
                "label": "Create this week's tab",
                "icon": "▶",
                "primary": True,
                "help": "Duplicate the LUCY TEMPLATE into this week's dated tab "
                        "(skips if it already exists — never overwrites).",
                "module": "automations.leaders_call.recognition_tab",
                "args_fn": lambda: ["--write"],
            },
        ],
    },
    {
        "id": "daily-rep-breakdown",
        "name": "Daily Rep Breakdown - ATT Program",
        "creator": "Megan",
        "emoji": "📊",
        "color": "#F472B6",
        "category": "🎯 Recruiting",
        "description": "Per-rep day-by-day production breakdown from "
                       "ownerville + Tableau — one tab per owner. "
                       "Monday wipes + scrapes the full week; Tue-Sun "
                       "incremental.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Pulls each rep's daily production from ownerville and "
            "Tableau into the Daily Rep Breakdown Sheet. Monday does a "
            "full wipe + re-scrape (so terminated reps drop off "
            "cleanly). Tue-Sun do an incremental update (yesterday's "
            "now-complete numbers plus today's partial).\n\n"
            "WHEN IT RUNS\n"
            "**Every day.** Monday is a fresh start; the rest of the "
            "week is additive."
        ),
        "sheet_url": "https://docs.google.com/spreadsheets/d/"
                     "1xgVE_e8bZimACgPdqcdNCr1qo4sedWect_zzEcUgEJY/edit",
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 15,
        },
        # Fully unattended via patchright (ownerville Tableau session) — no
        # pre-flight clicks. Empty list hides the section.
        "checklist": [],
        "post_run": {
            "message_success": "✅ Daily Rep Breakdown complete — Sheet "
                               "updated and you'll see a desktop "
                               "notification when it finishes.",
            "message_failed": "❌ Run failed. Check the log above, fix "
                              "the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Daily Rep Breakdown",
                "icon": "▶",
                "primary": True,
                "help": "Monday = full wipe + scrape. Tue-Sun = "
                        "incremental update.",
                "module": "automations.focus_office_att.daily",
                "args_fn": lambda: [],
            },
        ],
    },
    _office_metrics_card(),
    _b2b_metrics_card(),
    {
        "id": "fiber-activations",
        "name": "Fiber Activations Report",
        "creator": "Megan",
        "emoji": "🎯",
        "color": "#A78BFA",
        "category": "🎯 Fiber",
        "description": "Daily Wed→Tue fill on the 'Captainship Activations' tab — Raf's team activations + country activations + EOW sales + 60-day churn + activation rate. Then posts the blue + orange screenshots to Slack.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Pulls 6 Tableau numbers daily into the 'Captainship Activations' "
            "tab, then renders two PNGs (blue Fiber table + secondary tables, "
            "orange Country table) and posts them to #level10-alphalete.\n\n"
            "WHEN IT RUNS\n"
            "**Every day, Wed–Tue.** Each Wednesday inserts a new row for the "
            "new cycle.\n\n"
            "SLACK\n"
            "Replies in the weekly **'Activations Report Tracker WE MM.DD'** "
            "thread (created automatically each Wednesday, under Eve). Post "
            "name = PNG file name; Wednesday's Fiber post tags Rafael, Maud "
            "& Dylan."
        ),
        # Deep-links to the 'Captainship Activations' tab this run fills
        # (SHEET_ID/TAB_NAME in fiber_activations/run.py). The old link pointed
        # at the wrong workbook (1Ez-mbRO, the local-office sheet).
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E/edit"
                      "?gid=1505152764#gid=1505152764"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Fiber Activations done — sheet updated (day cell + Activations + EOW Sales + Churn + Activation Rate) and both screenshots posted to the WE tracker thread in #level10-alphalete.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Today's Fill",
                "icon": "▶",
                "primary": True,
                "help": "Fills today's day-of-week cell (Wednesday also inserts the new row), then posts the blue + orange screenshots to the weekly tracker thread in #level10-alphalete.",
                "module": "automations.fiber_activations.run",
                "args_fn": lambda: [],
            },
        ],
    },
    _tableau_trackers_card(),
    _tableau_box_card(),
    {
        "id": "owner-chat-texts",
        "name": "Owner Chat Texts → iMessage owner chats",
        "creator": "Megan & Claude",
        "emoji": "\U0001F4AC",
        # Same blue as the Tableau Country Trackers card above — this is their
        # delivery arm, so they read as one artwork family.
        "color": "#1F4E79",
        "category": "\U0001F4CA Metrics",
        "description": (
            "Texts the morning boards into the owner iMessage group chats as "
            "alphaletereporting@gmail.com (Lucy 1): all the Country Trackers "
            "as ONE PDF (a page per tracker) into \"Alphalete Owners "
            "\U0001F525 - Real\" at 7:30 AM, then the All Units WOW delta "
            "chart (owners numbered 1-n, sorted most-to-least apps) into that "
            "chat AND \"Alphalete A-Team Chat\U0001F525\U0001F525\" at 7:45 AM."
        ),
        "breakdown": (
            "WHAT IT DOES\n"
            "Two passes each morning, both from **Lucy 1** (Messages is signed "
            "in there as **alphaletereporting@gmail.com**):\n"
            "• **7:30 AM — Trackers.** Downloads the tracker PNGs already "
            "posted in **#alphalete-sales** (no second Tableau pull), bundles "
            "them into **one PDF** — a page per tracker, in channel order "
            "(Raf 8/23: one message, not nine) — and texts it into "
            "**Alphalete Owners \U0001F525 - Real**.\n"
            "• **7:45 AM — WOW board.** Re-sorts the All Units board "
            "most-to-least apps, renders the delta chart with the 1-n owner "
            "numbering, and texts it into **both** owner chats.\n\n"
            "IF SOMETHING'S LATE\n"
            "The PDF **waits** while any tracker is still missing from the "
            "Slack thread (the scheduler retries through the morning), and "
            "from **9:00 AM** it stops waiting and sends what's there with "
            "the gaps named in the caption. A board still short of yesterday "
            "(data gate) holds the same way. Per-day sent-markers make "
            "retries duplicate-proof: nothing ever texts twice.\n\n"
            "IF IT FAILS\n"
            "A pass that never completes posts a failure incident to "
            "**#claudecorrections-and-requests**, same as every scheduled "
            "report.\n\n"
            "SAFETY\n"
            "Chats are resolved by NAME on every send and the send refuses to "
            "guess between lookalikes. The Run button is a full DRY-RUN "
            "rehearsal — it fetches, renders, and resolves both chats but "
            "texts no one; only the two scheduled passes send."
        ),
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        # Base registry entry = the module WITHOUT --send: a safe full rehearsal.
        "run_rerun_id": "owner_chat_texts",
        "self_scheduled": True,
        # PHASE card (Megan 2026-08-23: "2 colors"): each pass publishes its own
        # scheduler id, and these strings must match the stored Report IDs
        # exactly or the pill sticks on the mid-colour. Listing both ids here is
        # also what keeps the second one from auto-registering a phantom card.
        # No approval_phase — the second pass is a machine, not a checkmark.
        # TWO PHASES, ONE CARD ID (Megan 2026-08-25: "this text did go out"
        # while the card read "no run logged"). This was a `phases` chain —
        # which resolves each phase id against the Activity log — but 1a5179a
        # added _HUB_CARD mappings routing BOTH halves to this card id, so the
        # phase ids stop appearing in the log entirely and the chain can never
        # complete. The two mechanisms cancel out. Keep the mapping (it is what
        # stops each half auto-registering a phantom library card) and count the
        # halves the other supported way: phase_runs counts DISTINCT Report
        # NAMES, and the halves already carry different ones ("… — Trackers
        # (iMessage)" vs "… — WOW Board (iMessage)"), so the 7:37 failure and
        # its 9:37 re-run still count ONCE — amber after trackers, green after
        # the board. [[reference_phase_pill_id_match]]
        "daily_runs": 2,
        "phase_runs": True,
        "schedule": {
            "frequency": "daily",
            "time": "7:30 AM",
            "time_label": "7:30 AM trackers · 7:45 AM WOW board",
            "estimated_minutes": 5,
        },
        "checklist": [],
    },
    _second_round_post_card(),
    {
        "id": "southshore-org-board",
        "name": "Southshore Org Sales Board → SOUTHSHORE ORG text",
        "creator": "Megan & Claude",
        "emoji": "\U0001F4F2",
        "color": "#1C3A63",
        "category": "\U0001F4CA Metrics",
        "description": (
            "Colten Wright's org scoreboard, texted every morning at 7:00 AM ET "
            "into the \"SOUTHSHORE ORG\" iMessage chat from Lucy 1: his 12 "
            "market managers by day, Units / Last Week / Prev Week, the Org "
            "Total, the last 4 weeks by day, and vs Prior Week / vs 4 Week AVG."
        ),
        "breakdown": (
            "WHAT IT DOES\n"
            "Right after the **Org Sales Board** fill, Lucy 1 draws ONE image "
            "(the layout Colten approved 9/30) and texts it into **SOUTHSHORE "
            "ORG** (29 people) at **7:00 AM ET**. **No Tableau pull of its "
            "own** — it reads the board's own NDS and B2B downloads.\n\n"
            "WHERE THE NUMBERS COME FROM\n"
            "• **10 NDS owners** — the board's NDS download: NDS-SN "
            "(RES-ATT-OOF) Workbook → Product Sales Summary(Rep) → saved view "
            "**Thisweekandlast** → sheet **Sales By ICD (Weekly View)**. "
            "Colten's board counts **WIRELESS + AIR** (what his own report "
            "counts — it matched to the unit); the Org Sales Board keeps "
            "WIRELESS only, unchanged.\n"
            "• **Eveliz Wright + Valeria Tristan** (B2B) — the board's B2B "
            "download: ATTTRACKER-B2B → **Sales By ICD (ATT) (V2)**.\n"
            "• **Last 4 weeks** — saved on Lucy 1 week by week. 9/6–9/27 came "
            "from Colten's own report; from W.E. 10.4 on it is all Tableau.\n\n"
            "ROSTER\n"
            "His 12, exactly as his report lists them — wider than the Org "
            "Sales Board's 'Colten Org' (which leaves out Karrington Moody "
            "and Justin Fermin).\n\n"
            "SAFETY\n"
            "Texts **once a day** (a per-day marker), never an all-zero board, "
            "and finds the chat by NAME every send. A failed run posts to "
            "**#claudecorrections-and-requests**. The **Run** button is a "
            "DRY RUN — it draws from the board's files and finds the chat but "
            "texts no one."
        ),
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        # Registry entry WITHOUT --send, so the button can never text 29 people.
        "run_rerun_id": "southshore_org_board_dry",
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            "time": "7:00 AM",
            "time_label": "7:00 AM ET (6:00 AM CT)",
            "estimated_minutes": 5,
        },
        "checklist": [],
    },
    {
        "id": "lucy-weather-forecast",
        "name": "Lucy Weather Forecast",
        "creator": "Megan",
        "emoji": "🌤️",
        "color": "#0EA5E9",
        "category": "📊 Metrics",
        "self_scheduled": True,
        "description": "Lucy posts the daily DFW weather forecast to "
                       "#alphalete-sales each morning — temp, precipitation, "
                       "recommended dressing, and what to bring for the field. "
                       "Pulled from Open-Meteo (no API key). Plain, fixed "
                       "layout — no AI.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Pulls today's Frisco/DFW forecast from Open-Meteo and posts a short, "
            "fixed-layout note as Lucy 🐺 to #alphalete-sales:\n"
            "**•** **Temp** — high / low.\n"
            "**•** **Precipitation** — chance + time + type, or 'none expected'.\n"
            "**•** **Recommended dressing** — weather-driven.\n"
            "**•** **Recommended to bring** — water / sunscreen / umbrella / "
            "bug spray.\n\n"
            "WHEN IT RUNS\n"
            "Daily at 6:00 AM CST on the mini, on its own job — no upload, no "
            "trigger."
        ),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "6:00 AM",
            "estimated_minutes": 1,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Weather forecast posted to #alphalete-sales "
                               "as Lucy.",
            "message_failed": "❌ Run failed. Check the log above, fix, then "
                              "run again.",
        },
        "actions": [
            {
                "label": "Post Today's Forecast",
                "icon": "▶",
                "primary": True,
                "help": "Pulls today's DFW forecast and posts it to "
                        "#alphalete-sales as Lucy. Runs from any machine.",
                "module": "automations.weather_alert.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "sales-board-mind-map",
        "name": "Sales Board Mind Map",
        "creator": "Megan",
        "emoji": "🧠",
        "color": "#7C5CE0",
        "category": "📊 Metrics",
        "self_scheduled": True,
        "description": "Lucy posts the office as a mind map every morning at "
                       "6:00 — the sales board drawn as a tree by trainer, "
                       "each name in its own week's colour off the board, new "
                       "starts tagged NEW and terminated reps removed. Goes to "
                       "#alphalete-lvl1-chat.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Rebuilds Raf's office as a tree from 'Alphalete SALES BOARD 2025' "
            "(the newest 'Sales Board WE m.d' tab) and posts it as one PNG:\n"
            "**•** **Parent** — the rep's 'Trainer' column, the same rule "
            "Carlos's B2B team tree uses. A rep trained by the office ('Raf & "
            "JD', 'Alphalete') or by somebody not on this board starts their "
            "own branch.\n"
            "**•** **Root** — the 'Team' column, so the map reads Se7en Sins / "
            "Ceaseless / Alphaletes / Hashiras / Mindset Engine.\n"
            "**•** **Colour** — the rep's week, read off the BACKGROUND OF "
            "THEIR OWN NAME CELL on the board. Recolour the board and the map "
            "follows the next morning; nothing to change here.\n"
            "**•** **New starts** — the people still onboarding on the dated "
            "'D2D OBCL m.d' tab of 'All in One Local Office - Raf', hung under "
            "whoever ran their 2nd round and tagged NEW.\n"
            "**•** **Terminated reps are removed** — all three ways the board "
            "marks it (Termination Date, a bare 'T' in any day block, "
            "'Terminated' in the new-starts box).\n\n"
            "ALSO ON IT\n"
            "Level 2+ leader cards (total active / leaders / in training / new "
            "starts for their whole tree) and a totals box per team plus the "
            "whole office.\n\n"
            "WHEN IT RUNS\n"
            "Daily at 6:00 AM Central on Lucy 1, on its own job — no upload, "
            "no trigger. Read-only: it writes nothing to any sheet."
        ),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "6:00 AM",
            "estimated_minutes": 2,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Mind map posted to #alphalete-lvl1-chat as "
                               "Lucy.",
            "message_failed": "❌ Run failed. Check the log above, fix, then "
                              "run again.",
        },
        "actions": [
            {
                "label": "Post Today's Mind Map",
                "icon": "▶",
                "primary": True,
                "help": "Rebuilds the map from today's sales board and posts "
                        "it to #alphalete-lvl1-chat as Lucy.",
                "module": "automations.sales_board_mind_map.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Preview Only (no post)",
                "icon": "👁",
                "help": "Builds and renders the PNG to "
                        "output/sales_board_mind_map/ without posting it "
                        "anywhere.",
                "module": "automations.sales_board_mind_map.run",
                "args_fn": lambda: ["--dry-run"],
            },
        ],
    },
    {
        "id": "energy-slack-fill",
        "name": "Energy Sales → Sales Board (from Slack)",
        "creator": "Eve",
        "emoji": "⚡",
        "color": "#F2C744",
        "category": "📊 Metrics",
        "description": "Fills the EN column for every Campaign = Energy rep on 'Alphalete SALES BOARD 2025' by reading the last running sales board the office posted in #alphalete-sales the night before. Replaces the hand-typing that had to happen before the morning Production post.",
        "breakdown": (
            "WHAT IT DOES\n"
            "The Energy reps are the one campaign on the Sales Board with no "
            "feed — their sales exist only in the running board the office "
            "re-posts in #alphalete-sales all evening ('Energy / Rivera ⚡ / "
            "Edgar ⚡ / Base 2/15'). Every re-post carries the whole day, so "
            "the last message of the night is the finished day. This reads it, "
            "counts the ⚡ per rep, matches them to the Energy rows on the "
            "week's tab, and writes each rep's EN cell for that day.\n\n"
            "IT ONLY EVER RAISES A NUMBER\n"
            "A sale that reached the board some other way stands — a rep is "
            "written only when Slack says MORE than the cell already holds. So "
            "re-running a day is safe and the number can never go backwards.\n\n"
            "WHEN IT HOLDS (writes nothing, says why)\n"
            "• no Energy block posted for that day\n"
            "• the block's own 'N/goal' tally disagrees with the lines — the "
            "only independent check on the read\n"
            "• a name matches no rep, or two reps, on the Energy roster\n\n"
            "WHEN IT RUNS\n"
            "Daily, just before the ~4 AM Alphalete Production post — whose "
            "'Energy Sales Board' image is rendered off exactly these cells."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1MC9pfKryQrRtcMthUBL2hOciDCaa83U059pz0N2CmHc/edit"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "3:50 AM",
            "estimated_minutes": 2,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Energy sales filled from #alphalete-sales. Anything it couldn't place is named in the log above — check before the Production post goes out.",
            "message_failed": "❌ Held or failed. The log says which day and why (no post / tally mismatch / a name it couldn't place). Nothing was written.",
        },
        "actions": [
            {
                "label": "Preview Yesterday",
                "icon": "👁",
                "primary": True,
                "help": "Reads last night's board and shows every rep against the cell already on the Sheet. Writes nothing.",
                "module": "automations.energy_slack_fill.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Fill Yesterday",
                "icon": "▶",
                "primary": False,
                "help": "Same read, then writes the EN cells. Only ever raises a number, so it's safe to run twice.",
                "module": "automations.energy_slack_fill.run",
                "args_fn": lambda: ["--apply"],
            },
        ],
    },
    {
        "id": "alphalete-production",
        "name": "Alphalete Daily Production Slack Post",
        "creator": "Eve",
        "emoji": "🐺",
        "color": "#6A4C93",
        "category": "📊 Metrics",
        "description": "Combines the two old manual morning screenshot posts into ONE dated '🐺 Alphalete Production' thread in #alphalete-sales AND #alphalete-lvl1-chat: Daily Production, an All Teams Sales Board, an Entry Level (Wk 1–4) board, a Back-to-Back Zeros callout, a Team Sales board per team, Highrollers of the day, and 3 rankings (Apps / New Internets / Wireless).",
        "breakdown": (
            "WHAT IT DOES\n"
            "Takes screenshots the Sales Board tab into clean PNGs and posts "
            "them as Lucy in one threaded post.\n\n"
            "IMAGES\n"
            "1. Daily Production — days already played only (Raf 8/23), no "
            "Leadership Status / Location, Teams table split into its own image\n"
            "2. All Teams Sales Board — the Teams table (current/last week Total "
            "Units + per-day Apps) as its own post (Raf 8/23)\n"
            "3. Daily Production — Entry Level — 1st–4th-week reps only "
            "(drops 5th-wk+ veterans), grouped by team, same trims as #1\n"
            "4. Back-to-Back Zeros — reps who rolled a 0 on both of the last two "
            "mandatory days (Sundays don't count; Monday compares Fri + Sat), by team\n"
            "5. Team Sales — one image per team (auto-counts from the sheet)\n"
            "6. Highrollers of the Day\n"
            "7. Total Week Production (Ranking based on Apps)\n"
            "8. Ranking based on New Internets\n"
            "9. Ranking based on Wireless\n\n"
            "The Energy Sales Board was section 5 until 2026-09-01; it went "
            "out with the Energy program.\n\n"
            "WHEN IT RUNS\n"
            "Daily, ~4 AM on the mini (before the manual post), into "
            "#alphalete-sales + a mirrored copy in #alphalete-lvl1-chat (Raf 8/23). "
            "Monday shows the fully-completed prior Mon–Sun week."
        ),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 8,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Alphalete Production posted — Daily Production, All Teams Sales Board, Entry Level, Back-to-Back Zeros, team boards, Highrollers, and the 3 rankings in the dated threads in #alphalete-sales + #alphalete-lvl1-chat.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Post Today's Production",
                "icon": "▶",
                "primary": True,
                "help": "Renders every section off a hidden copy of the Sales Board tab and posts them to the dated thread in #alphalete-sales. Best run on the mini (posts as Lucy).",
                "module": "automations.alphalete_production.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        # id matches the scheduler key + the manifest report id
        # (hub_schedule_status matches '-'/'_' variants), so the card's pill
        # and its calendar tiles read THIS report's runs and not nothing.
        "id": "rc-contact-sync",
        "name": "NDS Customer Contacts (RingCentral)",
        "creator": "Carlos",
        "emoji": "📇",
        "color": "#4A90D9",
        "category": "📊 Metrics",
        "description": "Takes yesterday's sales out of SaraPlus and adds each customer to Taylor's RingCentral contacts — business name, phone, and the rep's name in the notes — then posts a 'Customers who didn't receive wrap up text' header in #a-players-b2b and #alphalete-gp-sales with the customers nobody ever messaged listed in its thread.",
        "breakdown": (
            "WHY IT MATTERS\n"
            "A customer who was sold yesterday and never texted is a "
            "customer nobody is following up with. Carlos was adding these "
            "contacts by hand, one form at a time, and the only way to notice "
            "a missed follow-up was to remember it.\n\n"
            "SIGNING IN\n"
            "SaraPlus asks for an emailed verification code. Carlos has it "
            "filtered to alphaletereporting@gmail.com, so the report submits "
            "the password, reads the code out of that inbox and carries on — "
            "no one has to be at the machine. It only accepts a code that "
            "arrived AFTER it pressed the button; an older one is somebody "
            "else's login or already expired.\n\n"
            "WHERE THE NUMBERS COME FROM\n"
            "SaraPlus (Carlos's login) → Analytics → Detail Reports → Sales "
            "Order History → date range set to yesterday, Customer Type "
            "'Both' → the rep is the 'User Name' column, the business is "
            "'Business Name', the customer is 'Customer Name' and the number "
            "is 'Phone' — all on the same row.\n\n"
            "Customer Type matters: it defaults to 'Residential', so a run "
            "that left it alone would come back with no B2B customers at all "
            "and look like a quiet day.\n\n"
            "WHAT IT WRITES\n"
            "One RingCentral contact per customer in Taylor's address book "
            "— the line that texts them, so a reply comes in with a name on "
            "it instead of an unknown number:\n"
            "• Company = the business name\n"
            "• Phone = the primary phone, labelled Mobile\n"
            "• Notes = 'Rep Name: <the rep>'\n"
            "It never creates the same contact twice — the address book is "
            "checked by phone number first, so a re-run, a repeat customer, "
            "or a contact somebody already added by hand is left alone.\n\n"
            "THE FOLLOW-UP CHECK\n"
            "It then asks, for each customer, whether they were EVER messaged "
            "on that line — matched by phone number, and as a backstop by "
            "customer or business name. The window starts on the day of the "
            "sale and runs to now, so a customer sold at 5:55pm and messaged "
            "the next morning counts as contacted.\n\n"
            "It posts two messages in #a-players-b2b and again in "
            "#alphalete-gp-sales: a header — "
            "\"Customers who didn't receive wrap up text\" — and, in that "
            "header's thread, the names grouped under the rep who sold them. "
            "A re-run replies to the same header instead of posting a second "
            "one.\n\n"
            "WHEN IT RUNS\n"
            "Every morning on Lucy 2 — Carlos's SaraPlus login, Taylor's "
            "RingCentral login. A bare run is a DRY RUN and writes nothing."
        ),
        "assignees": ["Lucy 2"],
        # Both credentials live on Lucy 2 and nowhere else, so a Hub button
        # pressed from any other machine QUEUES the run there instead of
        # failing locally on a missing creds file.
        "run_machine": "Lucy 2",
        "schedule": {
            "frequency": "daily",
            # Mon–Sat, matching the scheduler's cadence. Without the list a
            # "daily" card is due EVERY day, so every Sunday — when B2B does
            # not sell and this deliberately does not run — would read as a
            # miss. Python weekday(): Monday = 0.
            "weekdays": [0, 1, 2, 3, 4, 5],
            "time": "4 AM flow",
            # login + one grid + one customer card per order; ~20 orders/day.
            "estimated_minutes": 8,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Yesterday's B2B customers are in RingCentral, and the un-texted ones were posted in the metrics thread.",
            "message_failed": "❌ Something didn't land. The log names it. The usual causes: the SaraPlus verification code never reached alphaletereporting@gmail.com, the SaraPlus password changed (it must be CARLOS's login), or the RingCentral token isn't Taylor's — the report stops rather than writing into the wrong address book.",
        },
        "actions": [
            {
                "label": "Add Yesterday's Contacts",
                "icon": "▶",
                "primary": True,
                "help": "Reads yesterday's B2B orders, adds any customer who isn't already in RingCentral, and posts the un-texted list into today's metrics thread.",
                "module": "automations.rc_contact_sync.run",
                "args_fn": lambda: ["--live"],
            },
            {
                "label": "Preview (writes nothing)",
                "icon": "👁",
                "primary": False,
                "help": "Shows exactly which contacts would be created and what the Slack post would say. Adds no contact and posts nothing.",
                "module": "automations.rc_contact_sync.run",
                "args_fn": lambda: ["--dry-run"],
            },
            {
                "label": "Check the SaraPlus page",
                "icon": "🔎",
                "primary": False,
                "help": "Read-only. Logs in and dumps what SaraPlus actually shows — the tabs, the date fields, the grid's column headers and the first customer card. Run this if the report says it can't find a column.",
                "module": "automations.rc_contact_sync.run",
                "args_fn": lambda: ["--probe"],
            },
        ],
    },
    {
        "id": "rc-contact-sync-raf",
        "name": "Raf Wrap-Up Check (RingCentral)",
        "creator": "Dylan",
        "emoji": "📞",
        "color": "#60A5FA",
        "category": "📊 Metrics",
        "description": "For every sale under Raf's SaraPlus code yesterday (all reps), checks whether the customer was ever texted on Dylan's RingCentral line, and posts the ones who weren't — grouped by rep — to #alphalete-sales. The NDS Customer Contacts report, mirrored for Raf's office.",
        "breakdown": (
            "WHAT IT DOES\n"
            "The twin of NDS Customer Contacts, for RAF's office. For each of "
            "yesterday's sales under Raf's SaraPlus code (ALL reps), it asks "
            "whether the customer was EVER messaged on **Dylan's** RingCentral "
            "line — the same account rc_autoread uses — matched by phone, and "
            "as a backstop by customer or business name. The window starts on "
            "the day of the sale and runs to now.\n\n"
            "IT POSTS\n"
            "A header — \"Reps that didn't send wrap ups\" — in "
            "#alphalete-sales, and in that header's thread each un-texted "
            "customer (name / phone / Internet·TV·Wireless) grouped under the "
            "rep who sold them, with the reps @tagged at the bottom. A re-run replies to the same header "
            "instead of posting a second one.\n\n"
            "NO CONTACTS ARE CREATED\n"
            "Dylan's RingCentral app can read messages but not contacts (no "
            "ReadContacts scope), so unlike the B2B report this one does the "
            "check and the post only.\n\n"
            "WHEN IT RUNS\n"
            "Every morning at 5 AM (Central) on Lucy 1 — Raf's SaraPlus login, Dylan's "
            "RingCentral login. A bare run is a DRY RUN and posts nothing."
        ),
        "assignees": ["Lucy 1"],
        # Raf's SaraPlus profile + Dylan's in-repo RingCentral creds both work
        # on Lucy 1, so a Hub button from any other machine QUEUES the run
        # there.
        "run_machine": "Lucy 1",
        "schedule": {
            "frequency": "daily",
            # Every day — the LaunchAgent fires daily at 05:00 Central; a day with
            # no sales posts nothing. Python weekday(): Monday = 0.
            "weekdays": [0, 1, 2, 3, 4, 5, 6],
            "time": "5 AM",
            "estimated_minutes": 6,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Checked yesterday's sales under Raf's code and posted the un-texted customers to #alphalete-sales.",
            "message_failed": "❌ Something didn't land. The log names it. The usual causes: the Raf SaraPlus pull on Lucy 1 is missing or stale (re-run 'Refresh Raf pull'), or the RingCentral token isn't Dylan's — the report stops rather than reading the wrong inbox.",
        },
        "actions": [
            {
                "label": "Check Yesterday + Post",
                "icon": "▶",
                "primary": True,
                "help": "Reads yesterday's sales under Raf's code and posts the un-texted customers, grouped by rep, to #alphalete-sales.",
                "module": "automations.rc_contact_sync_raf.run",
                "args_fn": lambda: ["--live"],
            },
            {
                "label": "Refresh Raf pull (Lucy 1)",
                "icon": "⟳",
                "primary": False,
                "help": "Logs into Raf's SaraPlus and refreshes the order handoff. Run this first if the check says the pull is missing or stale.",
                "module": "automations.rc_contact_sync_raf.pull_raf",
                "args_fn": lambda: ["--pull"],
            },
            {
                "label": "Preview (posts nothing)",
                "icon": "👁",
                "primary": False,
                "help": "Shows exactly what the Slack post would say, without posting.",
                "module": "automations.rc_contact_sync_raf.run",
                "args_fn": lambda: ["--dry-run"],
            },
        ],
    },
    {
        "id": "office-wrap-ups",
        "name": "Office Wrap-Up Check (all offices)",
        "creator": "Dylan",
        "emoji": "📞",
        "color": "#60A5FA",
        "category": "📊 Metrics",
        "description": "For every office in Raf's captainship, posts the reps who didn't send a wrap-up text to that office's Slack channel each morning — checked against Dylan's RingCentral line, off the org-wide Tableau Order Log (no per-office SaraPlus logins).",
        "breakdown": (
            "WHAT IT DOES\n"
            "The multi-office version of the Raf Wrap-Up Check. One pull of the "
            "org-wide Order Log, filtered per office by Owner Name; for each of "
            "yesterday's customers it asks whether they were EVER messaged on "
            "Dylan's RingCentral line, and posts the un-texted ones — grouped "
            "by rep, with each customer's phone + products (Internet / TV / "
            "Wireless) and the reps @tagged — to that office's own channel.\n\n"
            "OFFICES (12)\n"
            "Haytham, Trang, Hammad, Jacob, Joseph, Kash, Rashad, Aya, Cyrus, "
            "Nii, Cody, Salik. Channels from office_metrics.OFFICES (Hammad + "
            "Salik share #elite-prime-sales; Trang is the FRESH SUCCESS "
            "workspace).\n\n"
            "WHEN IT RUNS\n"
            "Every morning on Lucy 4. A bare run is a DRY RUN and posts nothing."
        ),
        "assignees": ["Lucy 4"],
        "run_machine": "Lucy 4",
        "schedule": {
            "frequency": "daily",
            "weekdays": [0, 1, 2, 3, 4, 5, 6],
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 15,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Posted each office's wrap-up status to its channel.",
            "message_failed": "❌ Something didn't land — the log names it (usually the Tableau Order Log being behind, or the RingCentral token). Re-run when the Order Log is fresh.",
        },
        "actions": [
            {
                "label": "Run Now (all offices)",
                "icon": "▶",
                "primary": True,
                "help": "Pulls the Order Log and posts each office's un-texted customers to its channel.",
                "module": "automations.office_wrap_ups.run",
                "args_fn": lambda: ["--live"],
            },
            {
                "label": "Preview (posts nothing)",
                "icon": "👁",
                "primary": False,
                "help": "Shows exactly what each office would post, without posting.",
                "module": "automations.office_wrap_ups.run",
                "args_fn": lambda: ["--dry-run"],
            },
        ],
    },
    {
        "id": "energy-crossref",
        "name": "Energy Cross-reference (webform check)",
        "creator": "Eve",
        "emoji": "🔎",
        "color": "#F2C744",
        "category": "📊 Metrics",
        "description": "Checks that every Energy sale from yesterday has its Google-Form ('webform') submission, and posts the result in that morning's 🐺 Alphalete Production thread — tagging the reps who still owe one, plus Rafael and Dylan. Replaces the check Evelyn was doing by hand every morning.",
        "breakdown": (
            "WHY IT MATTERS\n"
            "A rep doesn't get paid on a sale whose webform was never filled "
            "out. This is the daily nudge, sent to the people who owe one.\n\n"
            "IT COUNTS THE DAY THREE WAYS\n"
            "1. Slack — the last running Energy board of the night in "
            "#alphalete-sales\n"
            "2. Sales Board — the EN column on 'Alphalete SALES BOARD 2025'\n"
            "3. Webform — the 'Base Power Energy' form responses, filtered on "
            "'Date of Sale' (NOT the timestamp: reps file days late)\n\n"
            "WHO GETS TAGGED\n"
            "Each rep owes one form per sale and is asked for the HIGHER of "
            "their two sale counts, so nobody is let off because one source "
            "lagged. Whoever is short is tagged by name, then Rafael Hidalgo "
            "and Dylan Twaddle — always, even on a clean day.\n\n"
            "DOUBLE-FILED FORMS DON'T COUNT TWICE\n"
            "Two rows from one rep with the same phone number or the same "
            "customer are one sale, so a rep who submitted the same one twice "
            "still shows as owing the other. The post names it.\n\n"
            "IMAGES\n"
            "The Energy Sales Board (re-rendered, because the 4:34 AM copy "
            "predates the board's own fill) and the day's webform rows.\n\n"
            "WHEN IT RUNS\n"
            "Daily, right after the ~4 AM Production post creates the thread "
            "it replies into. It never starts a thread of its own."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1wwvSEQAYqeGfgguvUeBR5ebtmez0JSik4BCHKOswa50/edit"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "4 AM flow (after the Production post)",
            "estimated_minutes": 4,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Cross-reference posted in the day's 🐺 thread. Anyone short of a webform was tagged.",
            "message_failed": "❌ Held or failed. The log says why — no Energy sales in either source, the 🐺 thread isn't up yet, or a rep couldn't be matched to a Slack account.",
        },
        "actions": [
            {
                "label": "Preview Yesterday",
                "icon": "👁",
                "primary": True,
                "help": "Shows the rep-by-rep table and the exact message that would go out. Posts nothing.",
                "module": "automations.energy_crossref.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Post Yesterday's Check",
                "icon": "▶",
                "primary": False,
                "help": "Renders both images and posts the check as a reply in the day's 🐺 Alphalete Production thread, tagging the reps who owe a webform.",
                "module": "automations.energy_crossref.run",
                "args_fn": lambda: ["--post"],
            },
        ],
    },
    {
        "id": "fiber-owners-distro",
        "name": "AT&T Fiber Owners — Email Distro Sync",
        "creator": "Raf & Claude",
        "emoji": "🐺",
        "color": "#F59E0B",
        "category": "🎯 Fiber",
        "assignees": ["Lucy 1"],
        # Runs INSIDE the Sat + Sun 4am orchestrator batch, so it belongs in the
        # MORNING BATCH section with NO clock time on the pill (Megan 2026-08-02:
        # "if it's in the 4am run it goes in the morning run section, no time on
        # the pill"). self_scheduled:False puts it there; hide_schedule keeps a
        # time off the pill; weekdays [5,6] means it's only expected on the
        # weekend, so weekday passes don't flag it. The Sat/Sun split is the
        # per-day WHAT, not a clock time.
        "hide_schedule": True,
        "self_scheduled": False,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [5, 6, 0],
            "time_label": "Sat: add owners + post departures · Sun/Mon: finalize removals",
            "estimated_minutes": 2,
        },
        "description": "Keeps Raf's “AT&T Fiber Owners” email list matched to Kelly's weekly roster — adds new owners, and removes ones who left after a 24-hour ✅/❌ check in #l10-alphalete.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Reads **Kelly Pavone's weekly “AT&T ICD Owner Roster”** and keeps "
            "Raf's **“AT&T Fiber Owners”** Google Contacts list in sync:\n"
            "**•** **New owners** on the **Fiber + Hybrid** tabs are **added** "
            "right away (Wireless & B2B ignored).\n"
            "**•** **Owners who dropped off** the roster are posted in "
            "**#l10-alphalete**, one line each — **✅ keep / ❌ remove**.\n"
            "**•** Only **Eve / Raf / Megan / Maud**'s reactions count. **✅** "
            "keeps someone; no ✅ = removed the next day.\n\n"
            "SAFETY\n"
            "**•** Never drops an owner who just **changed their email**, or who "
            "is still on **any** roster tab.\n"
            "**•** **Backs up** the list before every change.\n\n"
            "WHEN IT RUNS\n"
            "**Saturday** posts the removal thread (off Friday's roster); "
            "**Sunday** finalizes it 24h later. Runs on the mini as Lucy."
        ),
        "checklist": [],
    },
    {
        "id": "captainship-activations",
        "name": "Captainship Activations (per-captain)",
        "creator": "Eve",
        "emoji": "🧑‍✈️",
        "color": "#8E7CC3",
        "category": "🎯 Fiber",
        "description": "Daily Wed→Tue fill of the 5 per-captain tabs (Wayne, Starr, Chan, Tony, Sahil): violet captain table + shared country table. Renders 6 PNGs and saves them to your Downloads folder (no Slack).",
        "breakdown": (
            "WHAT IT DOES\nOne Tableau pull → writes each captain's violet cells "
            "(activations, EOW, churn, appr) + the global country cells, then "
            "renders 6 PNGs (5 captain violet w/o the Payout col + 1 country) and "
            "saves them to your Downloads folder.\n\nDRIVE\nUpload to the "
            "'Captainship Activations - PNGs' Drive folder is OPTIONAL (the "
            "'Run + upload to Drive' button) and pending the Drive API being "
            "enabled — a failed/disabled upload never breaks the run.\n\nWHEN\n"
            "**On the scheduler — every day, Wed–Tue** (fully unattended, "
            "gated on the same Fiber Tableau session as Fiber Activations). "
            "You can also trigger it by hand here. Wednesday "
            "structure-only-inserts the new WE row. NO Slack."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "13-9f_aPDlPa6L6_Wash4ws7959mn822J__vB5OYmcB8/edit"),
        "assignees": ["Lucy 1"],
        "schedule": {"frequency": "daily", "time": "4 AM flow (when data's ready)", "estimated_minutes": 6},
        "checklist": [],
        "post_run": {
            "message_success": "✅ Captainship Activations done — 5 tabs filled (violet + country) and 6 PNGs uploaded to the Drive folder.",
            "message_failed": "❌ Run failed. Check the log, fix, re-run.",
        },
        "actions": [
            {
                "label": "Run Today's Fill",
                "icon": "▶",
                "primary": True,
                "help": "Pulls Tableau, fills the 5 tabs, renders the 6 PNGs and saves them to your Downloads folder.",
                "module": "automations.fiber_activations.captain_run",
                "args_fn": lambda: [],
            },
            {
                "label": "Run + upload to Drive",
                "icon": "☁",
                "primary": False,
                "help": "Same as Run Today's Fill, plus upload the PNGs to the Drive folder (needs the Drive API enabled; failures are non-fatal).",
                "module": "automations.fiber_activations.captain_run",
                "args_fn": lambda: ["--drive"],
            },
        ],
    },
    {
        "id": "captainship-drafts",
        "name": "Captainship Reports",
        "creator": "Eve & Claude",
        "emoji": "✉️",
        "color": "#8E7CC3",
        "category": "📊 Metrics",
        # TWO-PHASE card (Megan 2026-08-03): phase 1 = the 4am build of the 12
        # previews (report captainship-drafts), phase 2 = the Slack review post
        # + send-on-checkmark (report captainship_drafts_review). Same shape as
        # the Country Sales Board card: the pill is orange after the build and
        # turns green once the reports send. The two reports still run
        # separately — this only merges the Hub display. Was two cards
        # ("Captainship Report Drafts (12)" + the auto-registered "Captainship
        # Reports (a revisión)" library card, now hidden via the skip-set in
        # _read_shared_library).
        "description": "One card, two phases. **Build (4am):** renders the Captainship Report emails (Rafael + 5 fiber + 4 B2B + 3 NDS) as previews, in blocks — nothing sends. **Review (Slack):** each BLOCK posts its own PDF link inside the day's *Captainship Reports* thread in #revision-emails; a ✅ on a block mails that block's exact reviewed files, so a tanda goes out without waiting for the rest. Pill ramps as it goes: orange after the build, 🟣 **purple while it waits for the ✅s**, green once every block is approved.",
        "breakdown": (
            "PHASE 1 — BUILD (4am flow)\n"
            "**•** Builds every preview to output/, block by block (Fiber 1: "
            "Rafael → Fiber 2: Wayne, Starr → Fiber 3: Tony, Chan, Sahil → "
            "B2B → NDS) — Product Summary + "
            "Captainship Units, the churn buckets, and each captain's metric "
            "boxes (cancel rate, activation rate, ABP %, 6+ days out). Fiber "
            "adds the Fiber Activations PNG; B2B/NDS add the Team Stats "
            "Breakout shot.\n"
            "**•** Sends nothing. Re-running **replaces** that captain's "
            "preview for the day — no duplicates.\n\n"
            "DATES (deliberate split)\n"
            "**•** Sales / Captainship Units → the **PRIOR day** (a Tuesday run "
            "reports Monday).\n"
            "**•** Churn / Fiber Activations → **TODAY**.\n"
            "Don't pass a back-dated `--date` — it walks every section back a "
            "day.\n\n"
            "PHASE 2 — REVIEW + SEND (Slack), ONE BLOCK AT A TIME\n"
            "**•** Each block prints to its OWN PDF; **Lucy opens the day's "
            "*Captainship Reports* thread in #revision-emails and posts one "
            "link per block inside it** — a block is up for review as soon as "
            "it is built, not when the last one is.\n"
            "**•** A **✅ on a block** sends THAT block's exact files "
            "(mini's watcher, within 15 min) — what goes out can't differ "
            "from what was approved, and the other blocks keep waiting on "
            "their own ✅.\n"
            "**•** Pill: **orange** after the build, 🟣 **purple** once the "
            "links are posted and waiting, **green** only when EVERY block "
            "has been ticked. A day nobody approves never goes green.\n"
            "**•** **Send now — override** is the fallback if no ✅ comes.\n\n"
            "WHEN IT RUNS\n"
            "Tue–Sun, after the Sales Board fill, both churn runs, and the "
            "per-captain metric fills — never off a half-built board. Either "
            "phase failing fires the orchestrator alert.\n\n"
            "IF A SECTION IS BLANK\n"
            "*'Could not be captured on this run'* = the Sales Board render is "
            "signed out on the runner. Fix: `sheets_login check --machine "
            "\"Lucy 3\"`, then `sheets_login` (a human clears Google 2FA "
            "there). The runner is LUCY 3 since 2026-08-25 — not the mini."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2_iCFDdmBBLPQNQ8x8xLQPTUOJcxHOMRj5RWu6E/edit"),
        "assignees": ["Lucy 3"],
        # Phase 2 posts to Slack AS LUCY — route Hub-triggered runs to a Lucy so
        # a manual "Post to Slack" click can't post from a laptop under the
        # wrong user (same reason Country Sales Board pins run_machine).
        #
        # LUCY 1 -> LUCY 3 (2026-08-25), with captainship_knocks + captainship_
        # drafts. run_machine is a HARD PIN and does NOT follow schedule_config
        # the way `assignees` does (dashboard._machine_card_assignments only
        # rewrites assignees), so it has to be moved by hand or every Hub button
        # on this card keeps firing on Lucy 1 — where there is now no knock
        # manifest and no output/*.eml, so "Build the 12" would silently do the
        # 2h pull again and "Send now" would find nothing to mail.
        "run_machine": "Lucy 3",
        # THIRD PHASE = THE APPROVAL (Megan 2026-08-10: "a phase hub card that
        # goes green on approval so we have visual on it"). The first two rows
        # are both written by machines the moment they exit 0 — the build, then
        # the review POST — so the card used to turn green at ~4am with nobody
        # having read a thing. "captainship-drafts-approved" is written only
        # when review_gate --check finds Evelyn's ✅
        # (shared/review_approval.py), so the tile now sits PURPLE
        # "awaiting ✅" from the post until the approval, and only then greens.
        "phases": ["captainship-drafts", "captainship_drafts_review",
                   "captainship-drafts-approved"],
        "approval_phase": "captainship-drafts-approved",
        "schedule": {"frequency": "daily", "weekdays": [1, 2, 3, 4, 5, 6],
                     "time": "4 AM flow (when data's ready)", "estimated_minutes": 12},
        "checklist": [],
        "post_run": {
            "message_success": "✅ Built — the previews are in output/ as .html, grouped by block. Open them, check the numbers, then press 'Post to Slack for approval' (or let the 4am flow post them). Each block gets its own link and its own ✅.",
            "message_failed": "❌ Run failed. If §1 is blank the Sales Board render is signed out — run `sheets_login --machine \"Lucy 3\"` (the runner moved off the mini on 2026-08-25).",
        },
        "actions": [
            {
                "label": "1. Build + review them all",
                "icon": "👁",
                "primary": True,
                "help": "Builds every report, block by block (Fiber 1 → Fiber 2 → Fiber 3 → B2B → NDS), and writes them to output/ as .html you can open in a browser. Sends nothing and posts nothing. Check the numbers here first.",
                "module": "automations.captainship_drafts.run",
                "args_fn": lambda: ["--dry-run"],
            },
            {
                "label": "2. Post to Slack for approval",
                "icon": "📮",
                "primary": False,
                "help": "Prints ONE PDF PER BLOCK, drops each in Drive, and posts its link inside the day's Captainship Reports thread in #revision-emails. A ✅ on a block is what mails that block; a block already posted is left alone. Posts as Lucy from LUCY 3 (the runner since 2026-08-25) — the card routes there for you; don't run it from a laptop or it posts under your own account.",
                "module": "automations.captainship_drafts.review_gate",
                "args_fn": lambda: ["--post"],
            },
            {
                "label": "Send now — override",
                "icon": "📧",
                "primary": False,
                "help": "Skips the Slack ✅ and mails the EXACT files you just reviewed to every captain list (145 people) right now — every block at once. Rebuilds nothing. The fallback for a day the checkmarks never come — only press it once the numbers look right.",
                "module": "automations.captainship_drafts.run",
                "args_fn": lambda: ["--send-reviewed"],
            },
            {
                "label": "Send a test to myself",
                "icon": "🧪",
                "primary": False,
                "help": "Mails the reviewed reports to alphaletereporting@gmail.com instead of the real lists, so you can see exactly what the captains would get.",
                "module": "automations.captainship_drafts.run",
                "args_fn": lambda: ["--send-reviewed", "--to",
                                    "alphaletereporting@gmail.com"],
            },
        ],
    },
    {
        "id": "captainship-new-internet-wireless-churn",
        "name": "Captainship - New Internet & Wireless Churn",
        "creator": "Megan",
        "emoji": "🧭",
        "color": "#F59E0B",
        "category": "📊 Metrics",
        "description": "Daily fill of Raf's Captainship per-ICD churn rates (4 buckets: 0-30 / 30 / 60 / 90 day) for BOTH the Captainship New Internet and Wireless tabs. Pulls overall ICD churn (one row per ICD owner), not per-rep. No Slack post — sheet fill only.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Fills Raf's Captainship per-ICD churn rates "
            "(\"AT&T Fiber Metrics Report\" Google Sheet) "
            "on both the Captainship New Internet and Captainship "
            "Wireless tabs.\n\n"
            "TABS FILLED (on the AT&T Fiber Metrics Report sheet)\n"
            "• Captainship - New Internet Churn\n"
            "• Captainship - Wireless Churn\n\n"
            "WHEN IT RUNS\n"
            "Daily."
        ),
        # Deep-links to the Captainship churn tab this run fills.
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Xddk29xvB3LYp24KndVbijgTngUVSAuQ-r5tjh7uqO8/edit"
                      "?gid=1564052763#gid=1564052763"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Captainship Churn done — both tabs filled, sections sorted, blank-today rows hidden.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Captainship Churn (Both Tabs)",
                "icon": "▶",
                "primary": True,
                "help": "Pulls both Captainship Churn Crosstabs in one Tableau session + fills both tabs (skips today if already filled — pass --force-insert in CLI to override).",
                "module": "automations.captainship_churn.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "captainship-cancel-rate",
        "name": "Captainship - Cancel Rate (ATT Fiber)",
        "creator": "Eve",
        "emoji": "🚫",
        "color": "#F59E0B",
        "category": "📊 Metrics",
        "description": "Daily 0-30 and 30-60 day New Internet CANCEL rates per ICD owner, one tab per ATT Fiber captain (Wayne / Starr / Chan / Tony / Sahil). Runs right after the Captainship Churn fill. Cancel rate is a different metric from churn rate — this fills the Cancel Rate workbook, not the churn tabs. No Slack post — sheet fill only.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Fills each ATT Fiber captain's tab on the \"Captainship Metrics "
            "Report - Cancel Rate\" Google Sheet with today's cancel rates — "
            "the Captainship Avg plus one row per ICD owner. Today's column "
            "is inserted at B; the history shifts right.\n\n"
            "TABS FILLED\n"
            "• Cancel Rate - Wayne (ATT Fiber)\n"
            "• Cancel Rate - Starr (ATT Fiber)\n"
            "• Cancel Rate - Chan (ATT Fiber)\n"
            "• Cancel Rate - Tony (ATT Fiber)\n"
            "• Cancel Rate - Sahil (ATT Fiber)\n\n"
            "WHEN IT RUNS\n"
            "Daily, right after the Captainship Churn fill."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1P95BxzlmLKkuvcL0gqjD9EfEHPLniGN-m4eE9UsPe_E/edit"
                      "?gid=2129685820#gid=2129685820"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 4,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Cancel Rate done — all 5 captain tabs filled with today's column.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Cancel Rate (all 5 captains)",
                "icon": "▶",
                "primary": True,
                "help": "One Tableau session, one Metrics crosstab, all 5 captain tabs. Re-running the same day refreshes today's column instead of adding a second one.",
                "module": "automations.captainship_cancel_rate.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "owners-metrics-churn",
        "name": "Captainship Churn - Owners Metrics Report",
        "creator": "Megan",
        "emoji": "📑",
        "color": "#F59E0B",
        "category": "📊 Metrics",
        "description": "Daily per-ICD churn fills across the Owners Metrics Report sheet — one tab per captainship. Covers ATT Fiber (Wayne / Starr Rodenhurst / Chan Park / Tony Chavez / Sahil Multani), B2B (Carlos Hidalgo / Eveliz Wright / Luis Salazar), and NDS (Khalil Mansour / Colten Wright / Jairo Ruiz).",
        "breakdown": (
            "WHAT IT DOES\n"
            "Fills per-ICD churn rates on every captainship tab of "
            "the Owners Metrics Report Google Sheet.\n\n"
            "TABS FILLED — ATT Fiber (4 buckets: 0-30 / 30 / 60 / 90)\n"
            "• Churn - Wayne (ATT Fiber)\n"
            "• Churn - Starr Rodenhurst (ATT Fiber)\n"
            "• Churn - Chan Park (ATT Fiber)\n"
            "• Churn - Tony Chavez (ATT Fiber)\n"
            "• Churn - Sahil Multani (ATT Fiber)\n\n"
            "TABS FILLED — B2B (5 buckets: 0-30 / 30 / 60 / 90 / 120)\n"
            "• Churn - Carlos Hidalgo (B2B)\n"
            "• Churn - Eveliz Wright (B2B)\n"
            "• Churn - Luis Salazar (B2B)\n\n"
            "TABS FILLED — NDS (4 buckets: 0-30 / 30 / 60 / 90)\n"
            "• Churn - Khalil Mansour (NDS)\n"
            "• Churn - Colten Wright (NDS)\n"
            "• Churn - Jairo Ruiz (NDS)\n\n"
            "WHEN IT RUNS\n"
            "Daily at 7:00 AM CST."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1uFrT0EkkGT0QqlYTxw_uevZD3ObKxaVjWsvZAUDxK6c/edit"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Owners Metrics Churn done — all Fiber tabs filled, sections sorted, blank-today + 5-zero rows hidden.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Owners Metrics Churn",
                "icon": "▶",
                "primary": True,
                "help": "Pulls all captainship Crosstabs in one Tableau session + fills each tab (skips today's INSERT if already filled — pass --force-insert in CLI to override).",
                "module": "automations.owners_metrics_churn.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "captainship-activation-rate",
        "name": "Captainship Activation Rate (per-captain)",
        "creator": "Eve",
        "emoji": "📈",
        "color": "#10B981",
        "category": "📊 Metrics",
        "description": "Daily activation rates on each fiber captain's Activation Rate tab of the Captainship Metrics Report sheet — Wayne / Starr / Chan / Tony / Sahil. Two boxes per tab: 0-30 days (Rolling 4 Weeks) and 30-60 days.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Adds one dated column per day to both activation boxes on "
            "every fiber captain's tab — the Captainship Avg plus a row "
            "per ICD owner.\n\n"
            "TABS FILLED\n"
            "• Activation Rate - Wayne (ATT Fiber)\n"
            "• Activation Rate - Starr (ATT Fiber)\n"
            "• Activation Rate - Chan (ATT Fiber)\n"
            "• Activation Rate - Tony (ATT Fiber)\n"
            "• Activation Rate - Sahil (ATT Fiber)\n\n"
            "WHERE THE NUMBERS COME FROM\n"
            "Tableau → ATTTRACKER2_1-D2D → Metrics view → worksheet "
            "'Metrics Call Last week data (Internet)', filtered by "
            "Captain's Bonus Teams.\n"
            "• Box 'ACTIVATION 0-30 DAYS'   → column 'Rolling 4 Weeks'\n"
            "• Box 'ACTIVATION RATE 30-60 DAYS' → column '30-60 day New "
            "Internet activation rate'\n"
            "• Captainship Avg → that team's own 'Total' row (never an "
            "average of the owner cells — these are rates over different "
            "denominators).\n\n"
            "ONE PULL, FIVE TABS\n"
            "The Metrics crosstab is already grouped by captainship, so "
            "the run downloads it once and slices it per captain — this "
            "workbook has no per-captain views.\n\n"
            "WHEN IT RUNS\n"
            "Daily, right after the other per-captain metrics."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1P95BxzlmLKkuvcL0gqjD9EfEHPLniGN-m4eE9UsPe_E/edit"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "7:00 AM",
            "estimated_minutes": 4,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Captainship Activation Rate done — today's column added to both boxes on all 5 fiber tabs.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Captainship Activation Rate",
                "icon": "▶",
                "primary": True,
                "help": "One Metrics crosstab pull, sliced per captainship, then fills both activation boxes on all 5 tabs (refreshes today's column in place if it's already open — pass --force-insert in CLI to add another).",
                "module": "automations.captainship_activation_rate.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "captainship-abp-6days",
        "name": "Captainship ABP & 6 Days Out (per-captain)",
        "creator": "Eve",
        "emoji": "📐",
        "color": "#0EA5E9",
        "category": "📊 Metrics",
        "description": "Daily ABP % and % of ongoing 6+ days out sales on each fiber captain's tab of the 'Captainship Metrics Report - ABP and 6 days out' sheet — Wayne / Starr / Chan / Tony / Sahil. Two boxes per tab.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Adds one dated column per day to both boxes on every fiber "
            "captain's tab — the Captainship Avg plus a row per ICD "
            "owner.\n\n"
            "TABS FILLED\n"
            "• ABP & 6 days out - Wayne (ATT Fiber)\n"
            "• ABP & 6 days out - Starr (ATT Fiber)\n"
            "• ABP & 6 days out - Chan (ATT Fiber)\n"
            "• ABP & 6 days out - Tony (ATT Fiber)\n"
            "• ABP & 6 days out - Sahil (ATT Fiber)\n\n"
            "WHERE THE NUMBERS COME FROM\n"
            "Tableau → ATTTRACKER2_1-D2D → Metrics view → worksheet "
            "'Metrics Call Last week data (Internet)', filtered by "
            "Captain's Bonus Teams.\n"
            "• Box 'ABP %' → column 'New Internet ABP Mix % (Metrics)'\n"
            "• Box '% of Ongoing 6+ Days Sales' → column '% of sales "
            "scheduled 6+ days out (4 wks)'. That is the percentage "
            "Tableau shows in the TOOLTIP of the visible 6+-days count "
            "column — tooltip measures ship in the crosstab export, so no "
            "hovering is needed. It cannot be derived from the count.\n"
            "• Captainship Avg → that team's own 'Total' row (never an "
            "average of the owner cells — these are rates over different "
            "denominators).\n\n"
            "ONE PULL, EVERY TAB\n"
            "The Metrics crosstab is already grouped by captainship, so "
            "the run downloads it once and slices it per captain.\n\n"
            "WHEN IT RUNS\n"
            "Daily, right after the other per-captain metrics."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1XlHdh3OIQYmyY7VGTZWc-OK-rIlz6ClomLULyR5I0y0/edit"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "7:00 AM",
            "estimated_minutes": 4,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Captainship ABP & 6 Days Out done — today's column added to both boxes on all 5 fiber tabs.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Captainship ABP & 6 Days Out",
                "icon": "▶",
                "primary": True,
                "help": "One Metrics crosstab pull, sliced per captainship, then fills the ABP % and 6+-days-out boxes on all 5 tabs (refreshes today's column in place if it's already open — pass --force-insert in CLI to add another).",
                "module": "automations.captainship_abp_6days.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "captainship-penetration",
        "name": "Captainship Penetration (per-captain)",
        "creator": "Eve",
        "emoji": "📍",
        "color": "#F59E0B",
        "category": "📊 Metrics",
        "description": "Daily ONGOING fiber lead penetration per owner on each fiber captainship's Penetration tab (captain's own office left out) — Wayne / Starr / Chan / Tony / Sahil / Pat / Jess + Rafael. Feeds the 'Penetration Report' box of the captainship emails.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Adds one dated column per day to each captainship's "
            "Penetration tab — the Captainship Avg plus a row per ICD "
            "owner. The CAPTAIN'S OWN OFFICE IS LEFT OUT (Raf: captains "
            "get more leads from road trips and big cities, so their row "
            "reads off next to the rest).\n\n"
            "TABS FILLED\n"
            "• '<Captain>'s Captainship Penetration' in the Fiber "
            "Activations workbook (one per fiber captain)\n"
            "• Rafael: 'Captainship Penetration' in his own activations "
            "workbook, beside 'Captainship Activations'\n"
            "Created by the run the first time; never deleted.\n\n"
            "WHERE THE NUMBERS COME FROM\n"
            "Tableau → ATT Tracker 2.1 - D2D → Fiber Lead Performance "
            "(Office Level) → crosstab 'Office New Fiber Lead Penetration "
            "By Zip'.\n"
            "• Who is in each captainship → column 'Account Captain Email'\n"
            "• Owner % → 'Fiber Sales (Fixed) (copy)' ÷ 'ICD Workable Fiber "
            "Lead Count (copy)', 2 decimals\n"
            "• Captainship Avg → total sales ÷ total workable leads of the "
            "owners shown (weighted, not an average of the %s)\n"
            "The number is cumulative since the zips were assigned; Tableau "
            "recalculates it every day.\n\n"
            "COLORS (Raf's penetration legend, not the churn cuts)\n"
            "Red under 1% · Yellow 1%–1.49% · Green 1.5%+\n\n"
            "WHEN IT RUNS\n"
            "Daily on Lucy 3, before the captainship email build."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "13-9f_aPDlPa6L6_Wash4ws7959mn822J__vB5OYmcB8/edit"),
        "assignees": ["Lucy 3"],
        "schedule": {
            "frequency": "daily",
            "time": "6:00 AM",
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Captainship Penetration done — today's column added on every captainship's Penetration tab.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Captainship Penetration",
                "icon": "▶",
                "primary": True,
                "help": "One Tableau by-zip crosstab, split by Account Captain Email, then today's column on every captainship tab (a re-run the same day overwrites today's column).",
                "module": "automations.captainship_penetration.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "captainship-raf-metrics",
        "name": "Captainship Metrics - Rafael",
        "creator": "Eve",
        "emoji": "🧭",
        "color": "#E8612A",
        "category": "📊 Metrics",
        "description": "Daily cancel rate (0-30 / 30-60), activation rate (0-30 / 30-60) and 6+-days-out % for RAFAEL's captainship, on the three 'Captainship - …' tabs of his AT&T Fiber Metrics Report sheet. Same metrics the five fiber captains get, sliced to Raf's Team.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Adds one dated column PAIR per day (% + count) to every box on "
            "Rafael's three captainship tabs — the Captainship Avg plus a row "
            "per ICD owner on his team.\n\n"
            "TABS FILLED\n"
            "• Captainship - Cancel Rate (0-30 and 30-60 boxes)\n"
            "• Captainship - Activation Rate (0-30 and 30-60 boxes)\n"
            "• Captainship - 6 days out\n\n"
            "WHERE THE NUMBERS COME FROM\n"
            "Tableau → ATTTRACKER2_1-D2D → Metrics view → worksheet "
            "'Metrics Call Last week data (Internet)', rows where Captain's "
            "Bonus Teams = \"Raf's Team\", read at each owner's subtotal row.\n"
            "• Cancel 0-30 → '0-30 day New Internet cancel rate'\n"
            "• Cancel 30-60 → 100% − '30-60 day New Internet activation "
            "rate' (the workbook carries no 30-60 cancel column). A blank "
            "activation rate stays blank — no data is not a 100% cancel.\n"
            "• Activation 0-30 → 'Rolling 4 Weeks'\n"
            "• Activation 30-60 → '30-60 day New Internet activation rate'\n"
            "His 'Captainship - ABP' tab is NOT filled here — Rafael is a "
            "slug of the Captainship ABP & 6 Days Out report, which fills "
            "it off the same crosstab in the same pass.\n"
            "• 6+ days out → '% of sales scheduled 6+ days out (4 wks)', the "
            "tooltip measure — it cannot be derived from the visible count.\n"
            "• Captainship Avg → the team's own 'Total' row, never an average "
            "of the owner cells (rates over different denominators).\n\n"
            "THE 'units' COLUMN\n"
            "Counts come from the crosstab: cancels for the 0-30 cancel box, "
            "activations for the 0-30 activation box, the 6+-days count for "
            "that one. Tableau publishes NO count behind either 30-60 rate, "
            "so those units cells are left blank on purpose. Whether a tab "
            "HAS a units column at all is read off the tab each run, never "
            "assumed.\n\n"
            "FORMATTING\n"
            "The day's pair is re-stamped from the module's own style table "
            "instead of copying yesterday's column, so the borders can never "
            "drift the way the ABP tab's did.\n\n"
            "WHEN IT RUNS\n"
            "Daily, right after the per-captain fiber metrics."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Xddk29xvB3LYp24KndVbijgTngUVSAuQ-r5tjh7uqO8/edit"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "7:00 AM",
            "estimated_minutes": 4,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Rafael's Captainship metrics done — today's column pair added to all three tabs.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Captainship Metrics - Rafael",
                "icon": "▶",
                "primary": True,
                "help": "One Metrics crosstab pull, sliced to Raf's Team, then fills all five boxes across the three tabs (refreshes today's pair in place if it's already open — pass --force-insert in CLI to add another).",
                "module": "automations.captainship_raf_metrics.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Re-stamp the formatting",
                "icon": "🎨",
                "help": "Repair pass: re-applies the house style to EVERY day pair already on the three tabs. No Tableau pull, no new column.",
                "module": "automations.captainship_raf_metrics.run",
                "args_fn": lambda: ["--reformat"],
            },
        ],
    },
    {
        "id": "ongoing-1st-round-recruiter-retention",
        "name": "Ongoing 1st Round Recruiter Retention",
        "creator": "Megan",
        "emoji": "🎯",
        "color": "#2563EB",
        "category": "🎯 Recruiting",
        "description": "Weekly per-recruiter 1st-round retention for Raf's office — Scheduled / Showed Up / Retention % (Showed ÷ Scheduled) per week on the '1st rd Recruiter %' tab. Columns are week-ending Sundays; % color-coded (<45% red, 45–49.9% grey, ≥50% green); active schedulers highlighted.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Pulls AppStream's Retention Report (admin breakdown) for Raf's "
            "office and fills one block per week per recruiter: Scheduled (Sch), "
            "Showed Up (SU), and Retention % (Showed ÷ Scheduled).\n\n"
            "WEEKS\n"
            "Each column is a week ENDING on Sunday. AppStream only reports "
            "Sun–Sat weeks, so a column uses the AppStream week that ends the day "
            "before it — a ~1-week shift (Sundays are near-zero, so the weekly "
            "totals line up).\n\n"
            "COLORS & HIGHLIGHTS\n"
            "• Retention %: under 45% red, 45–49.9% grey, 50%+ green.\n"
            "• A recruiter's NAME turns yellow if they scheduled an interview in "
            "the latest week (active schedulers that week).\n"
            "• AI Messaging and Self Scheduled rows are tinted — interviews not "
            "booked by a person.\n\n"
            "ROWS\n"
            "Recruiters who scheduled an interview in the last 2 weeks sit on top, "
            "sorted by the latest week's retention (high → low). Those with none "
            "in the last 2 weeks drop to the bottom and are hidden.\n\n"
            "WHEN IT RUNS\n"
            "Mondays. Each run fills the latest week and catches up any missed "
            "weeks; existing history stays as-is."
        ),
        # Deep-links to the tab this run writes to, not the workbook root.
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4/edit"
                      "?gid=2024676935#gid=2024676935"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "weekly",
            "weekdays": [0],  # Monday
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 10,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Recruiter retention updated — week totals filled, recruiters sorted by retention, inactive rows hidden.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Recruiter Retention",
                "icon": "▶",
                "primary": True,
                "help": "Pull AppStream + fill all weeks on the Ongoing tab (week totals).",
                "module": "automations.recruiter_retention.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "daily-1st-round-recruiter-percent",
        "name": "Daily Recruiter 1st Round Retention",
        "creator": "Megan",
        "emoji": "🎯",
        "color": "#2563EB",
        "category": "🎯 Recruiting",
        "description": "Daily Mon–Fri recruiter scorecards for Raf's office on the 'Daily 1st rd Recruiter %' tab — Booked / Scheduled / Showed / Retention % per day + Total, with current week (Mon→today) and last week side by side. Alphabetized; inactive recruiters recycle to a hidden bottom; % color-coded.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Pulls AppStream's Retention Report (admin breakdown) for Raf's "
            "office and fills a daily Mon–Fri scorecard per recruiter.\n\n"
            "TWO CARDS PER RECRUITER\n"
            "• Left = current week, filled Monday → today (days after today "
            "stay blank).\n"
            "• Right = last week, full Mon–Fri.\n"
            "The day-header dates auto-update to the current week each run.\n\n"
            "COLORS\n"
            "Retention %: under 45% red, 45–49.9% grey, 50%+ green.\n\n"
            "ROWS / RECYCLING\n"
            "Recruiters are alphabetized. Anyone with no Booked/Scheduled/Showed "
            "for two weeks straight drops to the bottom and is hidden (never "
            "deleted) — they resurface at the top automatically when they get "
            "activity again. Manual Weekly/Daily goals in columns A/B travel with "
            "each recruiter, so they're never erased or misaligned.\n\n"
            "WHEN IT RUNS\n"
            "Monday–Friday, 8 AM."
        ),
        # Deep-links to the tab this run writes to, not the workbook root.
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4/edit"
                      "?gid=732929068#gid=732929068"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "weekdays": [0, 1, 2, 3, 4],   # Mon–Fri only
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 4,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Daily recruiter % updated — Mon→today + last week filled, alphabetized, inactive recycled to the hidden bottom.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Daily Recruiter %",
                "icon": "▶",
                "primary": True,
                "help": "Pull AppStream + fill the daily Mon–Fri scorecards (this week + last week).",
                "module": "automations.recruiter_retention.daily",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "country-metrics",
        "name": "Country Metrics",
        "creator": "Eve",
        "emoji": "🌎",
        "color": "#0EA5E9",
        "category": "📊 Metrics",
        "description": "Weekly New Internet Country Metrics + Sales/breakdown per captainship (Raf / Starr / Aron / Pat / Wayne / Sam / Chan / Tony / Sahil) on the 'Country Metrics' tab.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Pulls New Internet Country Metrics and Sales + Breakdown per "
            "Captainship.\n\n"
            "WHEN IT RUNS\n"
            "Thursdays. Each run fills the most recently finished week."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1w_KWAmlLfMR4kceaJmz_kyahnVslStTquVkVydysXTE/edit#gid=1044031962"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "weekly",
            "weekdays": [3],  # Thursday
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Country Metrics done — all 10 sections (COUNTRY + 9 captainships) filled for the latest weekending.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run This Week",
                "icon": "▶",
                "primary": True,
                "help": "Fills the most recently finished week's column (run Thursdays).",
                "module": "automations.country_metrics.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "int-wow-penetration",
        "name": "Int WoW Report - Penetration %",
        "creator": "Eve",
        "emoji": "📶",
        "color": "#0EA5E9",
        "category": "📊 Metrics",
        "description": "Weekly Fiber Lead penetration % per owner on the Int WoW Report sheet. Each Tuesday inserts a new weekending column (newest first) in the 'Penetration %' table from Tableau's Fiber Lead Performance view.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Pulls per-owner Fiber Lead penetration % from Tableau (ATT "
            "Tracker 2.1 - D2D / Fiber Lead Performance) and inserts a new "
            "weekending column at the LEFT (B) of the 'Penetration %' table "
            "— newest week first, older weeks shift right.\n\n"
            "WHEN IT RUNS\n"
            "**Tuesdays.** The weekending is the previous Sunday (Central).\n\n"
            "OWNER MATCHING\n"
            "Owner names are matched to the sheet through the ICD Aliases "
            "sheet, so spelling variants collapse to one person. Owners on "
            "the sheet that Tableau didn't report get '-%'. New owners are "
            "inserted alphabetically; look-alike names are logged (not "
            "inserted) so you can add an alias.\n\n"
            "TOTAL ROW\n"
            "The NATIONAL row = Tableau's 'Total general' Assigned Fiber Lead "
            "Penetration with Owner = (All).\n\n"
            "WATCH FOR\n"
            "Any % above 50% is logged as a WARNING (likely a Tableau glitch) "
            "but still written."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E/edit#gid=1630583673"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "weekly",
            "weekdays": [1],  # Tuesday
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Int WoW Penetration % done — new weekending column inserted at B, owners matched, '-%' filled, NATIONAL total set.",
            "message_failed": "❌ Run failed. Check the log above (a stale Tableau/ownerville session usually clears on a retry), then run again.",
        },
        "actions": [
            {
                "label": "Run This Week",
                "icon": "▶",
                "primary": True,
                "help": "Pulls Fiber Lead Performance from Tableau and inserts this week's column (weekending = last Sunday). Re-running the same week overwrites that column.",
                "module": "automations.int_wow_penetration.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Run a Specific Week",
                "icon": "📆",
                "needs_date": True,
                "help": "Pick any date in the target week; the weekending Sunday is computed automatically.",
                "module": "automations.int_wow_penetration.run",
                "args_fn": lambda d: ["--date", d.isoformat()],
            },
        ],
    },
    {
        "id": "org-sales-board",
        "name": "Alphalete Org Sales Board (Copy Tab)",
        "creator": "Megan",
        "emoji": "🏆",
        "color": "#10B981",
        "category": "📊 Metrics",
        "description": "Fills the Alphalete Org Sales Board COPY TAB — 7 daily product sections (Retail NL/Internet, Fiber, NDS, B2B, BOX, Retail JE) + all 10 captainship leaderboards from Tableau. Writes ONLY to the copy tab, never the live VA tab. The VAs no longer key their own tab, so this copy is the working board now.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Fills the Alphalete Org Sales Board: all 7 "
            "daily product sections (Retail NL, Retail Internet, ATT Fiber, "
            "ATT NDS, B2B, BOX, Retail JE) and all 10 captainship "
            "leaderboards.\n\n"
            "WHERE IT WRITES\n"
            "The **\"Alphalete ORG Sales Board\"** tab — the one and only board. "
            "It began as a sandbox copy of a tab the VAs keyed by hand; they "
            "stopped, so on 8/19 that old tab was archived + hidden and this "
            "one took the plain name. The daily board email + screenshots "
            "render from it.\n\n"
            "WHEN IT RUNS\n"
            "**Daily.** Only completed days fill; today + future stay blank.\n"
            "The weekly rollover fires **automatically on Tuesday** (the first "
            "run that day) — it freezes the finished week and shifts the 4-week "
            "history, then fills. It's keyed to the reporting week, so if "
            "**Tuesday's run is missed the next run rolls instead** (Wed, etc.) "
            "and still backfills every completed day. Nothing extra to do; "
            "re-running is safe (a no-op once that week is rolled).\n\n"
            "STILL MANUAL (not yet automated)\n"
            "Only **Frontier** (Verizon PDF) is keyed by hand now. **Retail JE** "
            "is automated — it pulls from Just Energy (Daily Sales by ICD) and "
            "auto-rolls to the current week (filled for the ICDs already on the "
            "board).\n\n"
            "ZERO-SALES ICDs\n"
            "An ICD with no sales this week shows **NS** — that's correct, and "
            "it fills the moment they sell."
        ),
        # Deep-links to the Alphalete ORG Sales Board tab this run fills.
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E/edit"
                      "?gid=129523613#gid=129523613"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 20,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Org Sales Board (copy tab) filled — 7 daily sections + 10 captainships, by program.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Daily Fill (Copy Tab)",
                "icon": "▶",
                "primary": True,
                "help": "Fills the copy tab's 7 daily sections + 10 captainships for the completed days this week. On Tuesdays it rolls the week over first automatically. Copy tab only — never the live VA tab.",
                "module": "automations.org_sales_board.run",
                "args_fn": lambda: ["--step", "daily", "--with-captainships",
                                    "--skip-compare"],
            },
        ],
    },
    {
        "id": "sales-board-screenshot-email",
        "name": "Org. Sales Board Email",
        "creator": "Megan",
        "emoji": "📧",
        "color": "#DC2626",
        "category": "📊 Metrics",
        "description": "Emails exact-sheet screenshots of the Org Sales Board (copy tab) — Product Summary, the RAF ORG current-vs-prior summary, the ALPHALETE ORG leaderboard, the daily sections, every in-org captainship, and the RAF/CARLOS/COLTEN/BEN ORG summaries. Rendered via the Sheets PDF export (no browser). Automated + review-gated: builds the preview, posts it to #revision-emails as Lucy, and sends only on a ✅ from Evelyn.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Emails the Org Sales Board as clean, exact-sheet screenshots "
            "(colors/fonts/borders match the sheet). Rendered from the COPY tab "
            "via the Google Sheets PDF-export endpoint — no browser, runs from "
            "any machine.\n\n"
            "STATUS — LIVE, REVIEW-GATED (Eve, 7/29)\n"
            "Runs on the scheduler again. The automated run does NOT send: it "
            "builds the day's preview, prints the PDF, drops it in Drive, and "
            "posts the link in #revision-emails as Lucy. The email goes out only "
            "when Evelyn ✅'s that post — the org-board-email-review "
            "agent (9am-8pm) then mails the already-captured images. A partial "
            "board never sends (data-gated).\n\n"
            "RECIPIENTS\n"
            "Proving list (Rafael + Megan). Full distro (three Gmail groups — "
            "Alphalete Org Owners, Carlos' Captain Team, Raf's Captain Team) is "
            "flipped on by adding --distro to the review checker's args, not "
            "here.\n\n"
            "WHEN IT RUNS\n"
            "Tue-Sun, right after the morning Sales Board fill (fresh numbers). "
            "Monday runs in the afternoon at 2:30pm via the board catch-up job — "
            "Sunday's numbers only fully arrive Monday afternoon. It never runs "
            "in the 4am batch, so it lives under ⏰ TIME SET REPORTS.\n\n"
            "PILL — THREE PHASES\n"
            "One card for the whole chain: phase 1 = the board fill, phase 2 = "
            "this email posted for review, phase 3 = the ✅. The pill sits "
            "ORANGE once the fill lands, goes 🟣 PURPLE while the PDF waits in "
            "#revision-emails, and turns GREEN only on an approver's "
            "checkmark. A failed fill or a day with no ✅ never shows green."
        ),
        # Deep-links to the Alphalete ORG Sales Board tab this email renders.
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E/edit"
                      "?gid=129523613#gid=129523613"),
        "assignees": ["Lucy 1"],
        # TWO-PHASE card (Megan 2026-08-03), same shape as Country Sales Board
        # Email: phase 1 = the board FILL (org-sales-board), phase 2 = THIS email
        # (sales-board-screenshot-email). Pill is ORANGE after the fill lands and
        # turns GREEN once the email actually sends (screenshot_email._publish_sent
        # → success row on the card's own id). Both reports still run separately;
        # this only merges the Hub display + drives the phase colors.
        # THIRD PHASE = THE APPROVAL (Megan 2026-08-10). The email row lands
        # when the gate POSTS the day's PDF for review, hours before anyone
        # reads it, so green used to mean "posted", not "sent".
        # "…-approved" is written only when review_gate --check finds an
        # authorised ✅ (shared/review_approval.py): PURPLE while it waits on
        # Evelyn, green on the checkmark that actually mails it.
        "phases": ["org-sales-board", "sales-board-screenshot-email",
                   "sales-board-screenshot-email-approved"],
        "approval_phase": "sales-board-screenshot-email-approved",
        # self_scheduled → renders under ⏰ TIME SET REPORTS (not the 4am MORNING
        # BATCH) because it never runs at 4am: Tue-Sun it posts mid-morning after
        # the board fill, and MONDAY it runs at 2:30pm via board-catchup (Sunday's
        # numbers only land Monday afternoon). Weekday-keyed time_label carries
        # each day's real timing on the tile — Mon shows 2:30 PM, Tue-Sun the AM
        # flow. All 7 keys set so the pill never falls back to the "· CST" default.
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            "time": "~7:00 AM (send on Eve's checkmark)",   # real cadence since Eve's 8/12 rework — card said 9:30 (stale, Megan 2026-08-22)
            "time_label": {
                "0": "Mon 2:30 PM CST",
                "1": "AM flow · sends on ✅",
                "2": "AM flow · sends on ✅",
                "3": "AM flow · sends on ✅",
                "4": "AM flow · sends on ✅",
                "5": "AM flow · sends on ✅",
                "6": "AM flow · sends on ✅",
            },
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Sales Board screenshot email sent.",
            "message_failed": "❌ Send failed — check the log above, fix, then re-run.",
        },
        "actions": [
            {
                "label": "Send Email (Rafael + Megan)",
                "icon": "▶",
                "primary": True,
                "help": "Manual override — renders every section of the copy tab to exact-sheet images and emails them to the proving list (Rafael, Megan) right now, bypassing BOTH the fill-complete guard and the #revision-emails review checkmark. The normal automated run is review-gated; use this only when you want to push the day's email by hand. Takes a couple of minutes.",
                "module": "automations.org_sales_board.screenshot_email",
                "args_fn": lambda: ["--force"],
            },
        ],
    },
    # RETIRED 2026-07-21 (Megan): the "Org Sales Board — VA Compare" card was
    # pulled from the Hub. Eve now hand-verifies that the automation is correct
    # and isn't writing into the VA tab, so the 9am machine compare is redundant
    # — and it was crying wolf on rollover-day formula-drift (see compare.py).
    # The compare module (automations.org_sales_board.compare) is kept for manual
    # runs; only the tile + the 'board_compare' scheduler entry were removed.
    {
        "id": "org-sales-board-slack",
        # Name carries the DESTINATION CHANNEL; the tile appends "· 8:30 AM CST"
        # from `schedule`, so the card reads:
        #   "Org Sales Board → #top-leaders-alphalete-org · 8:30 AM CST"
        "name": "Org Sales Board → #top-leaders-alphalete-org",
        "creator": "Megan",
        "emoji": "📸",
        "color": "#0EA5E9",
        # 📊 Metrics (not Ops) so it lands in ⏰ TIME SET REPORTS with the other
        # self-scheduled runs rather than the OPS divider.
        "category": "📊 Metrics",
        "description": "Posts the daily Org Sales Board image to #top-leaders-alphalete-org as Lucy — the post Jolie used to make by hand every morning. Screenshots the live board (all 8 sections) exactly as it looks on the sheet and titles it with yesterday's date.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Reads the **live** `Alphalete ORG Sales Board` tab and finds "
            "the 8 daily sections (Retail NL → Retail Internet) automatically.\n"
            "**•** Renders them as **one image**, exactly as the sheet looks "
            "(same colors, Running/Last/Previous week columns).\n"
            "**•** Posts to **#top-leaders-alphalete-org** as Lucy, titled with "
            "**yesterday's** date — e.g. `• *Org Sales Board 7/17*`.\n"
            "**•** Posts **once per day**; the later passes do nothing.\n\n"
            "WHEN IT RUNS\n"
            "**Every day at 8:30am CST**, including weekends, retrying every "
            "25 min as a safety net.\n\n"
            "SAFETY GATE\n"
            "Holds only if yesterday is **entirely empty** across every section "
            "(board never updated). It does NOT wait for 100% — Retail JE and "
            "Frontier legitimately lag a day and the board still posts."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E/edit"
                      "?gid=388012799#gid=388012799"),
        "assignees": ["Lucy 1"],
        # Runs on the mini — that's where Lucy's Slack token lives. A play from
        # any machine routes there (a laptop run would post as Megan, not Lucy).
        "run_machine": "Lucy 1",
        "run_rerun_id": "org_board_slack",
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            "time": "~6:55 AM (after fill + Box)",   # real cadence since Eve's 8/12 rework — card said 8:30 (stale, Megan 2026-08-22)
            "estimated_minutes": 2,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Org Sales Board posted to #top-leaders-alphalete-org.",
            "message_failed": "❌ Run failed. Check the log above, then run again.",
        },
        "actions": [
            {
                "label": "Post Now",
                "icon": "▶",
                "primary": True,
                "help": "Renders today's board and POSTS it to #top-leaders-alphalete-org as Lucy.",
                "module": "automations.org_sales_board.slack_post",
                "args_fn": lambda: ["--post"],
            },
        ],
    },
    # The two board EMAILS (Eve 2026-07-30). Same machinery as the Org Sales
    # Board email above — capture, post for review, send on a checkmark — but
    # one module (automations.board_emails) driving both boards.
    {
        "id": "all-units-board",
        "name": "All Units Org Sales Board",
        "creator": "Eve & Claude",
        "emoji": "📦",
        "color": "#7C3AED",
        "category": "📊 Metrics",
        "description": "Fills the 'All Campaigns Org Sales Board' tab: every rep's daily units summed across ALL campaigns, one line per person. Its screenshot rides in the Org Sales Board email — this board no longer sends a mail of its own.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Reads the eight campaign daily sections off the ORG board's Copy "
            "tab, sums each rep across all of them, and writes the Mon-Sun day "
            "values into this board's 'All Units' section. Everything else on "
            "the tab is formula-driven and auto-derives: running week total, "
            "the weekly leaderboard column, Product Summary, vs-Prior and the "
            "Grand Total.\n\n"
            "SHEET-DRIVEN\n"
            "Fills every rep row already on the board (0 if they had no sales) "
            "and never transcribes the source name list. A rep who sold on a "
            "campaign but has NO row here is FLAGGED, not silently dropped, so "
            "a new rep can't vanish from the ranking.\n\n"
            "ITS EMAIL LIVES IN THE ORG BOARD EMAIL (2026-07-31)\n"
            "This board used to mail Rafael + Maud on its own, behind its own "
            "#revision-emails gate. Eve merged the two: its four blocks are now "
            "a second section of the Alphalete Org Sales Board email, under a "
            "divider, and one checkmark releases both. Use the Org Sales Board "
            "Email card to build or send it — there is nothing to send "
            "here.\n\n"
            "RUNS AFTER THE ORG BOARD\n"
            "It reads what the ORG board's fill just wrote, so it is scheduled "
            "behind it and would show yesterday's numbers if run first."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E/"
                      "edit?gid=546263838"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "daily",
            "estimated_minutes": 3,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Board filled. Its screenshot goes out inside the Org Sales Board email.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Fill the board",
                "icon": "▶",
                "primary": True,
                "help": "Writes today's per-rep day values to the board (and rolls the week over on a Tuesday).",
                "module": "automations.all_campaigns_board.run",
                "args_fn": lambda: ["--apply", "--enable-rollover"],
            },
            {
                "label": "Preview only (no writes)",
                "icon": "👁",
                "help": "Shows exactly what would be written and touches nothing. This is the module's default.",
                "module": "automations.all_campaigns_board.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "reps-gross-paycheck",
        "name": "Reps Gross Paycheck records",
        "creator": "Eve & Claude",
        "emoji": "💵",
        "color": "#15803D",
        "category": "📊 Metrics",
        "description": "Fills each rep's 'Gross Paycheck' row in the Rep Records workbook from 'Got Paid' in Raf PNL 2026 — always ONE WEEK behind, because Thursday's paycheck is last week's settlement. Adds tabs for new reps, removes them for terminated ones.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Puts each rep's paycheck in the column headed with **this "
            "week's Sunday**, taking it from the PNL's **previous** Sunday. "
            "Run it Thursday **8/6** and the **8/9** column gets the PNL's "
            "**8/2** 'Got Paid' — what they collect that Thursday is what "
            "settled the week before.\n"
            "**•** A rep with **no money** that week gets a **'-'**, never a "
            "blank, so \"checked, nothing to pay\" can't be mistaken for "
            "\"nobody ran it\".\n"
            "**•** **New reps get a tab.** The signal is **Field Status = "
            "2nd Wk** on the newest sales board. The tab is cloned from the "
            "most recent rep tab, so it matches the ones beside it.\n"
            "**•** **Terminated reps lose theirs**, on **two** signals: a "
            "filled **Termination Date** on the sales board (*not* Field "
            "Status, which never says 'Terminated'), or a row in the PNL "
            "workbook's **Terminated Reps** log for someone who's also off the "
            "newest board. Neither list is complete alone — the board leaves "
            "the date blank for people who just stop showing up, and the log "
            "keeps a stale row for anyone who came back. Their cells are left "
            "untouched and the tab is saved to a CSV in "
            "**output/reps_gross_paycheck/deleted/** before it goes.\n"
            "**•** A tab that has run out of week columns grows by one "
            "'=previous+7', so the header dates stay in step.\n\n"
            "WHEN IT RUNS\n"
            "**Thursday, 9:00 AM Central.**\n\n"
            "IT NEVER OVERWRITES\n"
            "A cell that already carries something is left alone and counted "
            "in the summary. Re-running the same Thursday changes nothing.\n\n"
            "CATCHING UP\n"
            "**Backfill** fills every week from **6/28** through this one in a "
            "single pass — use it after a stretch of missed Thursdays.\n\n"
            "NAMES THAT DON'T MATCH\n"
            "A rep whose PNL spelling differs from their tab quietly fills "
            "'-'. Every one of those is listed at the end of the run with the "
            "closest PNL name; one row in "
            "**automations/reps_gross_paycheck/aliases.json** fixes it "
            "permanently."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1einjzUF1C4MzosbZPxDsAKpGZCi2ud4ckaD8L2gqaXM/edit"),
        "assignees": ["Lucy 1"],
        "run_rerun_id": "reps_gross_paycheck",
        "schedule": {
            "frequency": "weekly",
            "weekdays": [3],            # Thursday
            "time": "9:00 AM",
            "estimated_minutes": 4,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Paychecks written. Check the log for any '-' that should have been a number — that's a name spelling drift.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Preview (no writes)",
                "icon": "👁",
                "primary": True,
                "help": "Reads all three workbooks and prints exactly what would change — every cell, every tab it would add, every tab it would delete. Writes nothing.",
                "module": "automations.reps_gross_paycheck.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Fill This Week",
                "icon": "▶",
                "help": "Writes this week's column on the real workbook and adds tabs for the new (2nd Wk) reps. Terminated tabs are listed but NOT deleted.",
                "module": "automations.reps_gross_paycheck.run",
                "args_fn": lambda: ["--real", "--i-mean-it"],
            },
            {
                "label": "Fill + Remove Terminated",
                "icon": "🗑",
                "help": "The same fill, and it also DELETES the tabs of reps with a Termination Date on the sales board. Each deleted tab is saved to output/reps_gross_paycheck/deleted/ as a CSV first — that snapshot is the only way back. Preview it before using this.",
                "module": "automations.reps_gross_paycheck.run",
                "args_fn": lambda: ["--real", "--i-mean-it", "--delete-terminated"],
            },
            {
                "label": "Backfill from 6/28",
                "icon": "⏪",
                "help": "Fills every week from 6/28 through this one, plus a tab for every rep on the newest sales board who hasn't got one. Cells that already carry something are left alone.",
                "module": "automations.reps_gross_paycheck.run",
                "args_fn": lambda: ["--real", "--i-mean-it", "--backfill",
                                    "--all-missing-tabs"],
            },
        ],
    },
    {
        "id": "alphalete-sales-board",
        # + the Salesboard Fixer (4am, Lucy 4) on this board and on the
        # owners' boards: gates behind the fill, not cards of their own
        # (Eve 2026-10-19). + the rep-city check against Blue Ink (Tuesday
        # 4am, Lucy 2 -- the Blue Ink key lives there; Eve 2026-10-20).
        "phases": ["alphalete-sales-board", "sales-board-fixer",
                   "sales-board-fixer-owners", "sales-board-city-check"],
        # Named for what a person SEES it do: it texts the chats. "Alphalete
        # Sales Board sweep" read like a board fill and nobody could place it
        # when its alert appeared in #claudecorrections (Megan 2026-08-26).
        # The card ID is unchanged — it keys the Ops pill CSS and the Hub
        # Activity rows.
        "name": "Sales Text Updates",
        "creator": "Claude",
        # Ops, not Metrics: this is an always-on background job (every 5 min,
        # noon-midnight) like rc-autoread and sara-plus-issues, not a report that
        # runs once and is read. The category is what puts it under the OPS
        # divider; the amber pill is a SEPARATE per-card-id CSS rule in
        # dashboard.py -- `color` here does not drive the tile.
        "emoji": "\U0001F4C8",
        "color": "#F59E0B",
        "category": "\U0001F4F2 Ops",
        "description": (
            "Every 5 minutes of the selling day, reads SaraPlus for today's "
            "sales and fills the day's Int / Int Up / DTV / NL on the current "
            "'Sales Board WE m.d' tab \u2014 then texts the leaderboard and "
            "posts the hype in #alphalete-sales when something new lands."
        ),
        "breakdown": (
            "WHERE THE NUMBERS COME FROM \u2014 three SaraPlus passes\n"
            "**\u2022** ui.saraplus.com \u2192 **ReportingHub** \u2192 Order "
            "Dashboard, dated to the ONE day, read three times because no "
            "single Service filter carries everything: **AT&T** gives Internet "
            "/ Upgrades / AIA / Wireless Lines, **All** is the only view with "
            "**DTV**, and **AT&T Internet** gives **Records** (credit checks).\n"
            "**\u2022** The board's four columns are worked out from those: "
            "**Int** = Internet \u2212 Upgrades \u2212 AIA, **Int Up** = "
            "Upgrades + AIA, **DTV**, **NL** = Wireless Lines. SaraPlus's "
            "Internet total already contains the upgrades, so adding instead "
            "of subtracting would count each upgrade twice.\n\n"
            "WHAT IT WILL NOT TOUCH\n"
            "**Apps** (a formula) and **Roll Call**, any day that carries a "
            "roll-call letter (X / T / RT / STF \u2026), any day but **today**, "
            "and it never blanks a cell that holds a number \u2014 a short "
            "SaraPlus export is not evidence a sale didn't happen.\n\n"
            "WHO HEARS ABOUT IT\n"
            "**\u2022** **#alphalete-sales-knocking-data** (Slack; it was the "
            "Knocking Chat A-Players text until Raf moved it, 12/11) \u2014 the "
            "full leaderboard "
            "on every sweep that finds a new sale, plus once more at the end "
            "of selling (Mon\u2013Fri **8:00pm** / Sat **4:00pm**). This is "
            "also the only room told when a rep sold with no row on the "
            "board, or was added to one. (The Lvl 1's iMessage chat gets "
            "nothing \u2014 Raf 9/29, it isn't used.)\n"
            "**\u2022** **#alphalete-sales** \u2014 a hype line per sale, "
            "sized to the sale (an Int plus 5+ new lines shouts louder than a "
            "single unit), **and a credit-check heads-up**: "
            "*\u201cEdgar Camunez just ran 1 credit check (5 today).\u201d* A "
            "credit check is one step BEFORE a confirmed sale \u2014 early "
            "news only, and never written to the board.\n\n"
            "NEW MEANS AN INCREASE\n"
            "SaraPlus is cumulative within a day, so a sale is a count going "
            "UP against the previous sweep. A number that drops is treated as "
            "no news \u2014 not as a reset \u2014 so a hiccup can't "
            "re-announce the whole day.\n\n"
            "RUNS ON LUCY 1\n"
            "Not on load \u2014 Lucy 1 is the busiest box \u2014 but because "
            "the two iMessage groups only exist in its Messages. The load is "
            "fenced instead: its own Chrome profile, headless, nothing before "
            "7:00am, and a pid lock so a slow sweep is skipped rather than "
            "stacked. The Hub pill is painted by the first good sweep of the "
            "day, not by all 150."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1MC9pfKryQrRtcMthUBL2hOciDCaa83U059pz0N2CmHc/edit"),
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "alphalete_sales_board",
        "schedule": {
            "frequency": "daily",
            # EVERY DAY, from NOON (Megan 2026-09-22: "every day should be
            # 12-12 not just weekdays"). Both halves matter: with no weekdays
            # list or no time the Hub defaulted to 08:00 and read the sweep
            # as late every morning until its first real tick (2026-08-30),
            # and a "needs attention" row that is wrong daily teaches you to
            # skim the list. deploy/alphalete_sales_board_5min.sh bails on
            # `[ "$HOUR" -lt 12 ]`; config.DAY_END_HHMM stops it at 23:59.
            # Its twin card times-of-sales keeps its own Mon-Sat list: the
            # snapshot tab has no Sunday columns.
            "weekdays": [0, 1, 2, 3, 4, 5, 6],
            "time": "every 5 min, 12:00pm-midnight, every day (+ a 2am refresh of yesterday)",
            "estimated_minutes": 2,
        },
        "checklist": [],
        "post_run": {
            "message_success": "\u2705 Sweep done \u2014 today's block is up to date on the sales board.",
            "message_failed": "\u274C Sweep failed. `lucy logtail alphalete-sales-board` on Lucy 1 to see why.",
        },
        "actions": [
            {
                "label": "Preview (no writes)",
                "icon": "\U0001F441",
                "primary": True,
                "help": "Reads SaraPlus and prints the cells that WOULD change and the messages that WOULD go out. Writes nothing, texts nobody.",
                "module": "automations.alphalete_sales_board.run",
                "args_fn": lambda: ["--force"],
            },
            {
                "label": "Sweep now (write the board)",
                "icon": "\u25B6",
                "help": "Runs one sweep for real: fills today's Int / Int Up / DTV / NL. Sends no texts and no Slack.",
                "module": "automations.alphalete_sales_board.run",
                "args_fn": lambda: ["--apply", "--force"],
            },
            {
                "label": "Sweep now + notify",
                "icon": "\U0001F4E3",
                "help": "One full sweep: writes the board AND sends the leaderboard text plus the Slack hype for anything new since the last sweep.",
                "module": "automations.alphalete_sales_board.run",
                "args_fn": lambda: ["--apply", "--send", "--force"],
            },
        ],
    },
    {
        "id": "times-of-sales",
        "name": "Times of Sales",
        "creator": "Claude",
        # Ops, and a SEPARATE card from "Sales Text Updates" even though the
        # same 5-minute sweep drives both. They answer different questions and
        # fail independently: the sweep can be filling the board perfectly
        # while the Times of Sales tab gets nothing (a renamed tab, a col A
        # that ran out of dates), and folding it into the sweep's card would
        # hide exactly that. One card, one thing a person can check.
        "emoji": "\U0001F551",
        "color": "#F59E0B",
        "category": "\U0001F4F2 Ops",
        "description": (
            "Every half hour of the selling day, stamps the org's running "
            "New Internet and Total Units into the 'Times of Sales' tab "
            "— with the difference against YESTERDAY at that same clock "
            "time — and texts the same three numbers to Alphalete "
            "Partners."
        ),
        "breakdown": (
            "WHAT IT IS FOR\n"
            "Not the total — the board already carries that. The "
            "**pace**: 12 units at 4pm means something different on a day "
            "that had 8 at 4pm than on one that had 20. Every column is a "
            "clock time, so today's row can be read straight across against "
            "yesterday's.\n\n"
            "WHERE THE NUMBERS COME FROM\n"
            "**•** No extra login. It is handed the SaraPlus read the "
            "**Sales Text Updates** sweep already did, so a snapshot costs "
            "one Sheets read and one Sheets write.\n"
            "**•** **New Internet** = Internet − Upgrades − "
            "AIA. **Total Units** = New Internet + DTV + NL. Upgrades are "
            "deliberately NOT counted, so this Total Units is smaller than "
            "the leaderboard's TOTALS line, which does count them — two "
            "different questions, both going to the same chat.\n\n"
            "WHERE IT WRITES\n"
            "**•** Workbook **Alphalete SALES BOARD 2025** → tab "
            "**Times of Sales** → the row whose column A is today "
            "(*'Thursday, August 27, 26'*) → the three columns under "
            "that slot's time header. Columns are found by **header**, never "
            "by position.\n"
            "**•** **Delta** is today's Total Units minus yesterday's at "
            "the same slot. Yesterday blank → the Delta cell is left "
            "blank, never written as 0.\n\n"
            "HOW OFTEN\n"
            "**Every 30 minutes** — on the hour and the half hour. "
            "Mon–Fri **1:00pm–9:00pm** (17 a day), Saturday "
            "**12:00pm–6:30pm** (14), nothing on Sunday. Each one is a "
            "row update and one text. Saturday's 12:00 and 12:30 are "
            "**text only** — the tab has no column for them.\n\n"
            "MISSED SLOTS ARE BACK-FILLED — UP TO A POINT\n"
            "**•** If the runner was down, the blank slots before the "
            "current one are filled with the current totals — a flat "
            "line for that stretch, and right about what those cells are "
            "for: tomorrow reads them to say *'yesterday at 2:30'*. It "
            "stops at the first slot that already holds a number, and "
            "never back-fills a Delta.\n"
            "**•** At most **4 slots (two hours)**. Beyond that it is a "
            "cold start, not a gap, and the rest are left **blank** on "
            "purpose — stamping the current total across a whole "
            "afternoon would have tomorrow comparing against a number "
            "that never happened. The log names every slot it left "
            "blank.\n\n"
            "THE DATE COLUMN EXTENDS ITSELF\n"
            "Column A used to be typed by hand and ended **2026-09-16**. "
            "It is now kept **90 days ahead** automatically (append-only, "
            "column A only). This mattered because of how it failed: when "
            "the calendar ran out the texts kept arriving and stayed "
            "correct, and only the tab quietly stopped filling.\n\n"
            "RUNS ON LUCY 1\n"
            "Inside the 5-minute sweep, so it inherits its pid lock and its "
            "Chrome fencing. The slot is claimed BEFORE the scrape — a "
            "scrape takes 30–60 seconds, and asking the clock afterwards "
            "would stamp the 4:00 column with numbers read at 3:59. The Hub "
            "pill is painted by the first good snapshot of the day, not by "
            "all 34."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1MC9pfKryQrRtcMthUBL2hOciDCaa83U059pz0N2CmHc/"
                      "edit#gid=937816178"),
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "alphalete_sales_board",
        "schedule": {
            "frequency": "daily",
            # Mon-Sat. NOT [] -- an empty list reads as "never scheduled" and
            # the didn't-run watcher would never notice this card go quiet.
            "weekdays": [0, 1, 2, 3, 4, 5],
            "time": "every 30 min, 1:00pm-9:00pm (Sat 12:00pm-6:30pm)",
            "estimated_minutes": 2,
        },
        # A PHASE-COLOURED PILL, not the flat amber the always-on Ops cards
        # carry (Megan 2026-08-27). Those are permanently orange because they
        # report no run status at all; this one reports every snapshot, so the
        # pill can do something better than sit still -- it ramps as the day
        # fills in and reads green only once the last slot is in. Mon-Fri 17
        # snapshots, Saturday 14; Sunday is absent because it does not run.
        #
        # NOT `phase_runs` and NOT `phases`: those are for a chain of DIFFERENT
        # passes logging under different names. These are 17 repeats of one
        # pass, which is the BG Check Sync case -- the same name N times, and
        # it must still reach N.
        "daily_runs": {"0": 17, "1": 17, "2": 17, "3": 17, "4": 17, "5": 14},
        "checklist": [],
        "post_run": {
            "message_success": "✅ Snapshot done — the slot is stamped on the Times of Sales tab.",
            "message_failed": "❌ Snapshot failed. `lucy logtail alphalete-sales-board` on Lucy 1 to see why.",
        },
        "actions": [
            {
                "label": "Preview this slot (no writes)",
                "icon": "\U0001F441",
                "primary": True,
                "help": "Reads SaraPlus and prints the cells that WOULD change and the text that WOULD go to Alphalete Partners. Writes nothing, texts nobody.",
                "module": "automations.alphalete_sales_board.run",
                "args_fn": lambda: ["--force", "--times-slot",
                                    _latest_times_slot()],
            },
            {
                "label": "Snapshot now + text",
                "icon": "\U0001F4E3",
                "help": "Stamps the most recent slot on the Times of Sales tab AND texts it to Alphalete Partners. Use when a slot was missed.",
                "module": "automations.alphalete_sales_board.run",
                "args_fn": lambda: ["--apply", "--send", "--force",
                                    "--times-slot", _latest_times_slot()],
            },
        ],
    },
    {
        "id": "birthday-reminders",
        "name": "Birthday Reminders",
        "creator": "Claude",
        "emoji": "\U0001F382",
        "color": "#C026D3",
        "category": "\U0001F4CA Metrics",
        "description": (
            "Texts the **Admin Staff** iMessage chat the DAY BEFORE a rep\u2019s "
            "birthday, so somebody has a working day to get a photo and the "
            "birthday post is ready to go out on the actual day.\n\n"
            "Raf\u2019s ask (2026-09-13). **Raf\u2019s office only.** Most days "
            "it sends nothing \u2014 that is a clean run, not a miss."
        ),
        "breakdown": (
            "WHERE THE BIRTHDAYS COME FROM\n"
            "**\u2022** The **DOB LUCY** tab in *All in One Local Office - Raf* "
            "\u2014 `Rep Name` / `Birthday (MM/DD)` / `Source` / `Added` / "
            "`Skip` / `Notes`, found by LABEL, never by column position.\n"
            "**\u2022** Filled from each rep\u2019s **signed Blue Ink I-9** "
            "(`apex_new_starts/blueink_data.py` already read it; nothing kept "
            "it until now). 53 of 61 on the roster as of 2026-09-13 \u2014 the "
            "other 8 have no signed packet.\n"
            "**\u2022** **MONTH AND DAY ONLY.** The year never lands in the "
            "Sheet: it is PII with no purpose here, and \u201cis it "
            "tomorrow\u201d is all this ever asks.\n\n"
            "NOBODY TERMINATED EVER GETS A TEXT\n"
            "The tab is APPEND-ONLY \u2014 a terminated rep stays on it and is "
            "simply never texted, because pruning would cost every rehire "
            "their birthday (64 names on \u2018Terminated Reps\u2019 hold more "
            "than one row). Suppression happens at SEND time instead, and it "
            "wants POSITIVE evidence: the rep has to be on the current "
            "roster/board, not merely absent from a terminated list. That also "
            "gets rehires right, which a list lookup cannot.\n"
            "**\u2022** This report FAILS CLOSED, unlike the rest of the Hub. "
            "An unsent reminder costs nothing; one sent to somebody we let go "
            "costs a real apology. A degraded read texts NOBODY.\n"
            "**\u2022** **FFP still gets a birthday text** (Megan, "
            "2026-09-13) \u2014 only \u2018Terminated\u2019 blocks one. Being "
            "off on a Tuesday does not cancel your birthday.\n"
            "**\u2022** Live check on 2026-09-13: 12 of the 53 stored "
            "birthdays belong to terminated people. All 12 are blocked.\n\n"
            "RUNS ON LUCY 1\n"
            "Because the **Admin Staff** chat exists only in ITS Messages "
            "(9 participants \u2014 Megan is not in it, Lucy is). The room is "
            "resolved by NAME on every send, never a stored chat id, so a "
            "failure reads as \u201cLucy was removed from the chat\u201d "
            "rather than a silent skip.\n\n"
            "THE SOURCE IS ABOUT TO MOVE\n"
            "The weekly sales board is being retired for the ICD sales-board "
            "site. `liveness.read()` is the seam: it prefers the site roster "
            "and falls back to the board. It has NOT switched \u2014 that "
            "roster holds 61 reps all reading \u2018Active\u2019 with no "
            "termination ever recorded, so it cannot suppress anybody yet."
        ),
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "birthday_reminders",
        # \u23F0 TIME SET REPORTS, not the 4am batch: it has its own LaunchAgent
        # and a fixed clock time. Needs BOTH self_scheduled AND a category
        # outside {\U0001F4F2 Ops, \U0001F3E2 Other Offices} -- an Ops-category
        # card is routed to the Ops strip no matter what this says.
        # [[hub card rendering rules]]
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            "weekdays": [0, 1, 2, 3, 4, 5, 6],   # every day \u2014 birthdays don't skip weekends
            "time": "10:00 AM",
            "time_label": "Daily 10:00am",
            "estimated_minutes": 1,
        },
        "checklist": [],
        "post_run": {
            "message_success": "\u2705 Done \u2014 any birthday tomorrow has been texted (most days there is none).",
            "message_failed": "\u274C Couldn\u2019t reach the Admin Staff chat. `lucy logtail birthday-reminders` on Lucy 1.",
        },
        "actions": [
            {
                "label": "Preview (texts nobody)",
                "icon": "\U0001F441",
                "primary": True,
                "help": "Shows who has a birthday tomorrow, who was skipped and why, and resolves the Admin Staff chat so you can see it is still reachable. Sends nothing.",
                "module": "automations.birthday_reminders.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Text it now",
                "icon": "\U0001F382",
                "help": "Sends tomorrow's birthday reminder to the Admin Staff chat for real. Terminated reps are skipped whatever this button says.",
                "module": "automations.birthday_reminders.run",
                "args_fn": lambda: ["--send"],
            },
            {
                "label": "Who would we text?",
                "icon": "\U0001F50E",
                "help": "READ-ONLY: prints tomorrow's list with a reason beside every name that was skipped \u2014 terminated, off the board, or opted out by hand in the Skip column.",
                "module": "automations.birthday_reminders.run",
                "args_fn": lambda: ["--who"],
            },
            {
                "label": "Fill in missing birthdays",
                "icon": "\U0001F4C5",
                "help": "Sweeps the roster and adds anyone missing from the DOB LUCY tab, reading each signed Blue Ink I-9. Append-only: it never overwrites a birthday already there, and a disagreement is reported rather than resolved.",
                "module": "automations.birthday_reminders.backfill",
                "args_fn": lambda: ["--board", "--send"],
            },
        ],
    },
    {
        "id": "recruiting-day-texts",
        "name": "Recruiting Day Texts",
        "creator": "Claude",
        "emoji": "☀️",
        "color": "#D97706",
        "category": "\U0001F4CA Metrics",
        "description": (
            "Two texts to an ICD’s office iMessage group.\n\n"
            "**Morning:** today’s 1st rounds and 2nd rounds by time slot, "
            "plus new starts by name — a picture laid out like AppStream’s "
            "Timeslot Count page.\n"
            "**4pm:** only if they had new starts — “#/# showed, x% "
            "retention” + a Showed / No show picture.\n"
            "**Red \\*:** this morning’s 1st or 2nd rounds under 75% of "
            "that office’s usual 7am count on the same weekday (last 4 "
            "weeks; never vs a full day: most 1st rounds book same-day) → "
            "“You may want to reach out to your recruiting team.” Quiet "
            "until 2 weeks of mornings are on record.\n\n"
            "Megan’s ask (2026-11-13). **37 ECO offices mapped**, one "
            "iMessage group each. An office texts only once it is set to live "
            "in `recruiting_day_texts/config.py`.\n\n"
            "Each office runs on its OWN clock, Mon–Sat. The AppStream read "
            "goes to the lighter of Lucy 1 / Lucy 3; the text always leaves "
            "from Lucy 1."
        ),
        "breakdown": (
            "WHERE THE NUMBERS COME FROM\n"
            "**•** AppStream → the office → **Reports → Retention "
            "Details** (p=701) → TODAY’s column → click into each cell:\n"
            "  • `Total First Interviews` → 1st rounds (time = the "
            "‘1st interview date/time’ column)\n"
            "  • `Total Second Interviews` → 2nd rounds (‘2nd "
            "interview date/time’)\n"
            "  • `Total New Starts Scheduled` → new starts (names)\n"
            "  • `New Starts Showed Up` → who showed (4pm text)\n"
            "**•** Retention % = Showed Up ÷ Scheduled, same day.\n"
            "**•** Checked 11/13 on Raf’s office against Calendar → "
            "Timeslot Count: 76 1st rounds / 29 2nd rounds, every slot the same.\n\n"
            "NEVER A BLANK TEXT\n"
            "**•** Nothing on the calendar = no morning text. No new starts "
            "= no 4pm text.\n"
            "**•** A row missing from the report, or a detail page listing "
            "fewer people than its cell, fails that office instead of texting a "
            "half schedule."
        ),
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "recruiting_day_texts",
        "checklist": [],
        "post_run": {
            "message_success": "✅ Done — see the log for each office’s text.",
            "message_failed": "❌ An office couldn’t be read. `lucy logtail recruiting_day_texts`.",
        },
        "actions": [
            {
                "label": "Preview morning text",
                "icon": "\U0001F441",
                "primary": True,
                "help": "Reads today from AppStream, draws the picture, prints the text. Sends nothing.",
                "module": "automations.recruiting_day_texts.run",
                "args_fn": lambda: ["--mode", "morning"],
            },
            {
                "label": "Preview 4pm text",
                "icon": "\U0001F441",
                "help": "Today's new starts: who showed and the retention %. Sends nothing.",
                "module": "automations.recruiting_day_texts.run",
                "args_fn": lambda: ["--mode", "showed"],
            },
        ],
    },
    {
        "id": "gap-alerts",
        "name": "Knocks & Dispositions (self-serve)",
        "creator": "Claude",
        "emoji": "\u23F1\uFE0F",
        "color": "#B91C1C",
        "category": "\U0001F4CA Metrics",
        "description": (
            "The **KNOCKS & DISPOSITIONS** board \u2014 **Today\u2019s "
            "Activity** (every rep and their knock count) over **Reps Over 15 "
            "Min Gap** (who has gone quiet, how long, and when they last "
            "knocked) \u2014 sent through the selling day to every office that "
            "asked for it.\n\n"
            "Owners enroll themselves at "
            "**lucyeco.streamlit.app/daily-dispositions**: they pick any number of "
            "iMessage chats, Slack channels and inboxes, **each on its own "
            "clock** (every 15 / 30 / 60 minutes, or set times at First "
            "Knocks, Money Lap and End of Day), plus their own timezone and "
            "field hours. Nothing sends until Megan confirms and the runner "
            "proves the office \u2014 impersonation and the iMessage room \u2014 "
            "and switches it on."
        ),
        "breakdown": (
            "WHAT IS ON THE CARD \u2014 two panels, Carlos\u2019s order\n"
            "**\u2022** **Today\u2019s Activity** \u2014 every rep and their "
            "knock count for the day, a crop of OwnerVille\u2019s own "
            "**p=88** panel. Added 2026-08-27: Raf asked for the knock numbers "
            "he had seen on Carlos\u2019s post.\n"
            "**\u2022** **Reps Over 15 Min Gap** \u2014 who has gone quiet, "
            "how long, and when they last knocked.\n"
            "If the activity screenshot fails the gap card still goes out "
            "alone, under its old title \u2014 the gaps are the part that "
            "pages people, the knock counts are context.\n\n"
            "WHERE THE NUMBERS COME FROM\n"
            "**\u2022** v2.ownerville.com \u2192 **Time Tracker (p=510)** "
            "\u2192 its own JSON feed "
            "(`report_timeTracker.cfc?method=getTimeTrackingData`), dated to "
            "TODAY, campaign pinned to **RES AT&T** "
            "(`invD2DClientId=3`).\n"
            "**\u2022** A rep is on the card when **minutesSinceLastKnock > "
            "15** \u2014 the same threshold Carlos\u2019s B2B card has used "
            "since July, so both offices mean the same thing by "
            "\u201cinactive\u201d.\n"
            "**\u2022** The card is REDRAWN from that data, not screenshotted: "
            "OwnerVille\u2019s live gap widget never renders under the "
            "automation browser (only a hidden template loads).\n\n"
            "CARLOS\u2019S REPS GET THEIR OWN CARD, IN HIS OWN ROOMS\n"
            "Fourteen of his reps have been dispositioning on **Raf\u2019s** "
            "OwnerVille since 2026-09-25. They are off Raf\u2019s board and off "
            "his gap list \u2014 a leader in Raf\u2019s room cannot chase "
            "somebody else\u2019s rep \u2014 and their own board, with their own "
            "gap list and the same teal Chan Park line, is texted **every 15 "
            "minutes** to "
            "**NEW A Players** and **ATT B2B Leaders**. Same pull, no second "
            "login. The roster is `total_knocks.guests.GUEST_REPS`; the two rooms "
            "are `config.RAF[\"guests\"]`.\n\n"
            "SORTED BY WHO HAS BEEN DARK LONGEST\n"
            "Not alphabetically like the B2B card. The rep who has been quiet "
            "two hours is the point of the message, and a phone shows the top "
            "of a picture.\n\n"
            "NEVER TWO CARDS BACK TO BACK\n"
            "A card is refused if the chat got one less than **5 minutes** ago, "
            "whoever asked for it. The scheduled cadence is not the risk \u2014 "
            "a launchd job fires the moment it is reloaded and again after a "
            "wake, and the button above runs on top of whatever the schedule is "
            "already doing. Two near-identical cards two minutes apart is how a "
            "room learns to stop reading them.\n\n"
            "IT WILL NOT TEXT AN EMPTY CARD\n"
            "Nobody over the threshold is good news, not news \u2014 and a "
            "\u201cno reps over 15 min gap\u201d picture arriving all "
            "afternoon is how a room learns to mute the alert that "
            "matters.\n\n"
            "THE DAY\n"
            "**\u2022** **Mon\u2013Fri 1:30pm \u2013 10:00pm**\n"
            "**\u2022** **Saturday 10:45am \u2013 6:30pm** \u2014 its own "
            "START, not just its own end: Saturday is the one day the field is "
            "out in the morning, and it ends earlier because the field goes in "
            "earlier.\n"
            "**\u2022** **Sunday** off entirely.\n"
            "The end matters more than the start: once the field stops "
            "knocking EVERY rep reads \u201cinactive 90 min ago\u201d and the "
            "card degenerates into the whole roster.\n\n"
            "RUNS ON LUCY 1\n"
            "Because that is the machine iMessage is set up on \u2014 the "
            "Partners chat exists only in its Messages. The room is resolved "
            "by NAME on every send, never a stored chat id, so a failure reads "
            "as \u201cLucy was removed from the chat\u201d. Load is fenced: "
            "its own browser profile, headless, one JSON call a tick, a pid "
            "lock so a slow tick is skipped rather than stacked. The Hub pill is "
            "painted by the first good tick of "
            "the day, not by every one after it."
        ),
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "gap_alerts",
        # THE FIELD DAY, not a morning slot (Megan 2026-09-04). With no `time`
        # the Hub falls back to 8:00 AM, so "Needs attention" called this report
        # late from 9am every day for a card whose first tick is 1:30pm — and
        # listed it on Sunday, when it is off entirely. THE WINDOW LIVES IN
        # gap_alerts/config.py (DAY_/SATURDAY_*_HHMM), which is the only copy
        # the code reads: Mon-Fri 1:30pm-10:00pm, Sat 10:45am-6:30pm, Sunday
        # never. Saturday's different start is deliberately NOT modelled here
        # (one card carries one clock) — a Saturday tick that never happens is
        # flagged from 2:30pm instead of 11:45am, late rather than wrong.
        "schedule": {
            "frequency": "daily",
            "weekdays": [0, 1, 2, 3, 4, 5],   # Mon-Sat; Sunday off
            "time": "1:30 PM",
            "time_label": "Mon\u2013Fri 1:30\u201310pm \u00b7 Sat 10:45\u20136:30",
            "estimated_minutes": 1,
        },
        "checklist": [],
        "post_run": {
            "message_success": "\u2705 Tick done \u2014 the gap card is current.",
            "message_failed": "\u274C Tick failed. `lucy logtail gap-alerts` on Lucy 1 to see why.",
        },
        "actions": [
            {
                "label": "Preview (texts nobody)",
                "icon": "\U0001F441",
                "primary": True,
                "help": "Pulls the Time Tracker, renders the card, and resolves every room it would post to — the Alphalete Partners chat, the Alphalete A-Team Chat and #alphalete-lvl1-chat — so you can see they are all still reachable. Sends nothing.",
                "module": "automations.gap_alerts.run",
                "args_fn": lambda: ["--force"],
            },
            {
                "label": "Text it now",
                "icon": "\U0001F4E3",
                "help": "One tick for real: renders the current gap card and sends it to whichever of Raf's three destinations are due — all three every 30 minutes, with the Alphalete Partners chat on the opposite half hour from the Alphalete A-Team Chat and #alphalete-lvl1-chat, so nobody in both chats gets the same board twice. Skips if nobody is over 15 minutes, or if a room already got a card in the last 5 minutes.",
                "module": "automations.gap_alerts.run",
                "args_fn": lambda: ["--send", "--force"],
            },
            {
                "label": "Show the raw rows",
                "icon": "\U0001F50E",
                "help": "READ-ONLY: dumps what the Time Tracker feed returns right now (name, minutes since last knock, last knock time). For when the card looks wrong or comes back empty.",
                "module": "automations.gap_alerts.run",
                "args_fn": lambda: ["--probe"],
            },
        ],
    },
    # THE B2B HALF, on Lucy 2. Same code, same board, different OwnerVille
    # login — Lucy 1 is Raf's (D2D), Lucy 2 is Carlos's (B2B), and an office
    # can only be impersonated from the box that can see it. Its own card
    # because each runner publishes its own pill: one shared card would have
    # the two boxes overwriting each other and one of them always looking dead.
    # ID SLUG-MATCHES the report id `gap_alerts_b2b`.
    {
        "id": "gap-alerts-b2b",
        "name": "Knocks & Dispositions — B2B",
        "creator": "Claude",
        "emoji": "\u23F1\uFE0F",
        "color": "#B91C1C",
        "category": "\U0001F4CA Metrics",
        "assignees": ["Lucy 2"],
        "run_machine": "Lucy 2",
        "run_rerun_id": "gap_alerts_b2b",
        "self_scheduled": True,
        "description": (
            "The **KNOCKS & DISPOSITIONS** board for **B2B** offices \u2014 the "
            "same two panels the D2D card posts, run from Lucy 2 because that "
            "is the box whose OwnerVille login can see a B2B office.\n\n"
            "Owners enroll themselves at "
            "**lucyeco.streamlit.app/daily-dispositions** and pick a B2B campaign; "
            "the enrollment is routed to this box automatically. Everything "
            "else \u2014 the destinations, the per-destination cadence, the "
            "field hours, the confirm-then-preflight gate \u2014 works exactly "
            "as it does on the D2D card."
        ),
        "breakdown": (
            "WHY IT IS A SEPARATE CARD\n"
            "**\u2022** One codebase, two runners. `config.for_this_machine` "
            "hands each box only the offices it can reach, from the one shared "
            "`onboarded_offices.json`.\n"
            "**\u2022** Each publishes its OWN pill \u2014 sharing a card "
            "would have the two boxes overwriting each other, and whichever "
            "ran second would make the other look like it never ran.\n\n"
            "STATUS\n"
            "**\u2022** **Not installed yet.** The LaunchAgent on Lucy 2 is "
            "still to be created, and the B2B disposition grid has not been "
            "proved scrapeable \u2014 `knocks_pull` knows the fiber, wireless "
            "and Energy Wells shapes and no B2B one. Until both are done this "
            "card has a report id and no runs.\n"
        ),
    },
    {
        "id": "terminated-reps",
        "name": "Terminated Reps",
        "creator": "Eve & Claude",
        "emoji": "🚪",
        "color": "#B45309",
        "category": "📊 Metrics",
        "description": (
            "Reads this week's tab on the Alphalete SALES BOARD 2025, files "
            "every newly-terminated rep into 'Terminated Reps' on the Raf "
            "tracker, and posts the day's list in #revision-emails inside that "
            "week's thread. Live on the real tab."
        ),
        "breakdown": (
            "WHERE THE TERMINATIONS COME FROM — two places, marked two ways\n"
            "**•** **The roster** (top of the tab): terminated = the rep's "
            "**Termination Date** column is filled in. **# Days Worked** is "
            "read from the board's own formula, never recomputed.\n"
            "**•** **The 'New Starts/Raf' box** (bottom): terminated = the "
            "first weekday roll-call cell reading **Terminated**. That "
            "weekday gives both the date and the day count — a new start's "
            "week begins Monday.\n"
            "Miss either one and half the terminations go unfiled: the roster "
            "never says the word 'Terminated', and new starts never get a "
            "Termination Date.\n\n"
            "WHAT IT WRITES\n"
            "**Rep Name**, **Lead Rep** (always *Raf*), **# Days Worked**, "
            "**Termination Date**, **Year**. It does **not** touch "
            "**Ownerville** or **Slack Deact** — those checkboxes record that "
            "a human went and deactivated the accounts, so they stay unticked "
            "for you.\n\n"
            "WHERE IT APPENDS\n"
            "Straight after the **last filled name**. The tab has thousands of "
            "pre-seeded checkbox rows below that, plus one hole mid-history "
            "(row 1979, a cleared name), and both would swallow an append that "
            "just looked for the first empty row.\n\n"
            "THE SLACK THREAD\n"
            "One parent per week in **#revision-emails** — **'Terminated Reps WE 8.9'** — with each "
            "day's terminations posted as a reply inside it. The post lists what the BOARD says was terminated that day, not what the run happened to file, so a row you entered by hand still shows up. A new week starts "
            "a new thread. A day with nobody terminated posts nothing, and a "
            "week with nobody never opens a thread.\n\n"
            "IT READS TWO WEEK TABS\n"
            "A new week tab appears every **Monday**, and the weekend's "
            "roll-call keeps being filled in on the **old** one afterwards — "
            "so the previous tab is read too (bounded to the last 4 days). "
            "Without it, a rep marked on Monday against Saturday is never "
            "filed by anyone.\n\n"
            "RUNNING IT TWICE IS FREE\n"
            "Rows are deduped on **name + termination date**, ±1 day (the same "
            "person can legitimately appear twice — rehired, then let go "
            "again — but never twice inside a day), and the Slack reply skips "
            "anyone already named in this week's thread. A second pass the "
            "same day writes nothing and posts nothing."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4/edit"
                      "?gid=835099438#gid=835099438"),
        "assignees": ["Lucy 1"],
        "run_rerun_id": "terminated_reps",
        "schedule": {
            "frequency": "daily",
            "estimated_minutes": 3,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Terminated Reps read — anything new is filed and the day is posted in #revision-emails.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Now",
                "icon": "▶",
                "primary": True,
                "help": "Files any new terminations into the REAL 'Terminated Reps' tab and posts the day in #revision-emails. Safe to click twice — it dedupes against both the tab and the thread.",
                "module": "automations.terminated_reps.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Preview (no writes)",
                "icon": "👁",
                "help": "Reads the board and prints who WOULD be filed and the message that would go to #revision-emails. Writes nothing, posts nothing.",
                "module": "automations.terminated_reps.run",
                "args_fn": lambda: ["--dry-run"],
            },
            {
                "label": "Run on the sandbox tab",
                "icon": "🧪",
                "help": "Writes to a duplicate 'Terminated Reps SANDBOX' tab in the same workbook (created on first use) and doesn't post to Slack. For testing a change before it goes near the real tab.",
                "module": "automations.terminated_reps.run",
                "args_fn": lambda: ["--sandbox"],
            },
        ],
    },
    {
        "id": "mobrium-list",
        "name": "Mobrium List",
        "creator": "Eve & Claude",
        "emoji": "⭐",
        "color": "#7C3AED",
        "category": "📊 Metrics",
        "description": (
            "Friday 10am: drops the reps who are gone off the 'Mobrium List' "
            "tab and adds the week's new starts, with their email and phone "
            "pulled from OwnerVille. Live on the real tab."
        ),
        "breakdown": (
            "WHO COMES OFF\n"
            "Anyone the **'Terminated Reps'** tab or this week's **SALES "
            "BOARD** names as terminated — unless one of two things says "
            "otherwise:\n"
            "**•** Their tracker **Notes** say **FFP**. Those stay, by your "
            "rule.\n"
            "**•** OwnerVille still lists them as an active rep **and** the "
            "termination is at least a week old. That's a rehire — Tadana "
            "Manyangadze was let go in May and is training new starts now.\n"
            "The one-week floor is what stops a same-day termination from "
            "reading as a rehire: OwnerVille takes a day or two to retire "
            "somebody, so for a few hours they look terminated *and* active.\n\n"
            "WHO GOES ON\n"
            "Everybody in the board's **'New Starts/Raf'** box who isn't on "
            "the list yet and isn't already terminated. They're **inserted in "
            "first-name order**, not appended — the tab is sorted and an "
            "append would show.\n\n"
            "WHERE THE EMAIL AND PHONE COME FROM\n"
            "**OwnerVille → Sales Reps** (the p=20 page), which is the only "
            "place the phone numbers exist and the only trustworthy place for "
            "the email. The board's own email column **drifts out of step "
            "with its names** — on WE 8.9, David Redmon's row carried Carlo "
            "Ferrino's address — so it's only used for someone OwnerVille has "
            "never heard of, and only when the address plausibly belongs to "
            "them. Anyone left without details is still added, and named at "
            "the end of the run so you can fill them in.\n\n"
            "RUNNING IT TWICE IS FREE\n"
            "A second pass the same day finds nothing to remove and nobody "
            "new, and says so. Every run — preview included — writes the "
            "tab's before-state to **output/mobrium_list/**, which is the only "
            "undo for a deleted row."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4/edit"
                      "?gid=1978603621#gid=1978603621"),
        "assignees": ["Lucy 1"],
        "run_rerun_id": "mobrium_list",
        "schedule": {
            "frequency": "weekly",
            "day": "Friday",
            "time": "10:00 AM",
            "estimated_minutes": 4,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Mobrium List updated — terminated reps removed, this week's new starts added.",
            "message_failed": "❌ Run failed. Check the log above — nothing was written unless it says otherwise.",
        },
        "actions": [
            {
                "label": "Run Now",
                "icon": "▶",
                "primary": True,
                "help": "Updates the REAL 'Mobrium List' tab: removes the terminated, adds this week's new starts. Rows get DELETED — the before-state is saved to output/mobrium_list/ first. Safe to click twice.",
                "module": "automations.mobrium_list.run",
                "args_fn": lambda: ["--real", "--i-mean-it"],
            },
            {
                "label": "Preview (no writes)",
                "icon": "👁",
                "help": "Prints exactly who would come off, who would go on, and where each email and phone came from. Touches nothing.",
                "module": "automations.mobrium_list.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Run on the sandbox tab",
                "icon": "🧪",
                "help": "Does the whole job for real on a duplicate 'Mobrium List SANDBOX' tab in the same workbook. The only way to actually watch it delete and insert without risking the live list.",
                "module": "automations.mobrium_list.run",
                "args_fn": lambda: ["--sandbox", "--fresh-sandbox"],
            },
        ],
    },
    {
        "id": "country-sales-board",
        "name": "Country Sales Board",
        "creator": "Eve & Claude",
        "emoji": "🌎",
        "color": "#0D9488",
        "category": "📊 Metrics",
        "description": "Two phases on one card: (1) the 4am fill writes the Country Sales Board tab from Tableau and rolls the week over every Tuesday — the REAL tab the country reads; (2) at 9:30 AM an exact-sheet screenshot is emailed to Rafael & Maud, after Evelyn ✅s it in #revision-emails. The pill is orange after the fill, 🟣 purple while it waits for the ✅, and green only on the approval.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Pulls the D2D **'This Week'** crosstab and writes only the "
            "**Mon-Sun day cells** on the real Country Sales Board tab. "
            "Everything else (leaderboard, totals, summary) is formula-driven. "
            "A rep with no sales gets a real **0**, never a blank.\n\n"
            "WHEN IT RUNS\n"
            "**Daily in the 4am flow**, right after the Org Sales Board fill "
            "(completed days only). On **Tuesday** the first run **auto-rolls "
            "the week** — "
            "snapshotting to a backup tab first; if Tuesday is missed the next "
            "run rolls instead, and re-running is safe. ⚠️ The VAs must **not** "
            "also roll this tab — two rollovers corrupt the leaderboard; restore "
            "from the backup tab if it happens.\n\n"
            "SELF-CHECK\n"
            "After writing, it confirms **yesterday** carries numbers; a "
            "blank/zero day **fails on purpose** so you get an alert, not a "
            "silently empty board. Unmatched names fill **0** and are flagged — "
            "fix a selling rep's spelling drift on the **ICD Aliases** sheet.\n\n"
            "PHASE 2 — 9:30 AM EMAIL\n"
            "After the fill, a second step emails an exact-sheet screenshot "
            "(board + per-day delta chart) to **Rafael + Maud**. It posts the "
            "day's image in **#revision-emails** (not before 9:30) and sends "
            "nothing until **Evelyn** ✅s it — the mini's watcher picks "
            "up the approval within 15 min and mails exactly what was approved. "
            "The card's pill turns **green** on that ✅; while the image is "
            "posted and waiting it sits 🟣 **purple** (*awaiting ✅*), and it is "
            "**orange** before that (fill done, nothing posted yet)."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1w_KWAmlLfMR4kceaJmz_kyahnVslStTquVkVydysXTE/edit"
                      "?gid=1121646560#gid=1121646560"),
        "assignees": ["Lucy 1"],
        # Needs the warm ownerville/Tableau session, which lives on the runner.
        "run_machine": "Lucy 1",
        "run_rerun_id": "country_sales_board",
        # TWO-PHASE card (Megan 2026-08-02): phase 1 = the 4am fill, phase 2 =
        # the 9:30am screenshot email. One card for the chained pair instead of
        # two. Reports still run separately; this only merges the Hub display.
        # Phase 2's id is the UNDERSCORE form `country_sales_board_email` — that is
        # what the email actually publishes to Hub Activity since it became an
        # orchestrator-materialized card (verified 2026-08-07: it stores underscore,
        # last hyphen row was 8/2). With the old hyphen here the phase never matched
        # and the pill sat stuck at 1/2 (orange) even after a clean send. The
        # phase-list string must match the stored Report ID EXACTLY — there is no
        # normalization in _week_run_statuses. (Megan 2026-08-07)
        # THIRD PHASE = THE APPROVAL (Megan 2026-08-10) — same shape as the Org
        # board card. Phase 2 lands when the day's image is POSTED for review,
        # so green used to mean "posted". "…-approved" is written only when
        # review_gate --check finds Evelyn's ✅
        # (shared/review_approval.py): PURPLE while it waits, green on the ✅.
        # This one IS hyphenated and that is not an oversight — the gate writes
        # it straight to Hub Activity (no resolve_card in the path), so the
        # stored id is exactly `<board.report_id>-approved`.
        "phases": ["country-sales-board", "country_sales_board_email",
                   "country-sales-board-email-approved"],
        "approval_phase": "country-sales-board-email-approved",
        "schedule": {
            "frequency": "daily",
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Country Sales Board filled — day cells written, leaderboard and summary re-derived.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run Daily Fill",
                "icon": "▶",
                "primary": True,
                "help": "Pulls the D2D 'This Week' crosstab and fills the completed days on the real Country Sales Board tab. On Tuesdays it rolls the week over first (snapshotting the tab beforehand).",
                "module": "automations.country_sales_board.run",
                "args_fn": lambda: ["--real", "--i-mean-it", "--enable-rollover"],
            },
        ],
    },
    {
        "id": "att-owners-list",
        "name": "ATT Owners List (weekly roster)",
        "creator": "Eve & Claude",
        "emoji": "🧾",
        "color": "#7C3AED",
        "category": "📊 Metrics",
        "description": "Every Friday: fills last week's column on the 'ATT owners list' tab from Tableau, marks who joined the program and who didn't sell, posts the summary in #revision-emails, and seeds any new owner into all three Country Sales Board boxes.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Downloads the crosstab from **ATT Tracker 2.1 - D2D / "
            "D2D 1-PAGERV2 (Internet Only)** — the worksheet behind the "
            "**'D2D PAGE 2 LAST WEEK'** page — so it always reads the week that "
            "CLOSED, never the one in progress.\n"
            "**•** Fills that week's column on the **ATT owners list** tab: the "
            "person's name where they sold, a **red** blank where they didn't, "
            "and a brand-new **yellow** row for anyone who has never been on "
            "the list.\n"
            "**•** Posts to **#revision-emails**: who joined, who came back "
            "after a gap, and who had no sales.\n"
            "**•** Adds every brand-new owner to **all three Country Sales "
            "Board boxes** (leaderboard, daily breakdown, delta chart) so their "
            "sales have a row to land in the next morning.\n\n"
            "THE COLOURS MEAN SOMETHING\n"
            "**Yellow** = not in the program yet / the week they joined. "
            "**Red** = was in the program, no sales this week. Nobody is ever "
            "removed — the weeks beside a red cell are how you tell a quiet "
            "week from someone who left.\n\n"
            "WHEN IT RUNS\n"
            "**Fridays**, for the week ending the previous Sunday. Re-running "
            "the same week is safe: it rewrites the same column and says so.\n\n"
            "IT REFUSES RATHER THAN GUESS\n"
            "The Tableau worksheet is pinned to a RELATIVE week, so the run "
            "reads the dates back out of the export and **stops** if they "
            "aren't the week it meant to fill. It also stops if the column "
            "already holds different names than the pull — that means somebody "
            "filled it by hand (`--overwrite` to replace it anyway).\n\n"
            "THE HISTORY HAD A CROOKED PATCH\n"
            "The 4/19 and 4/26 columns were once pasted one row low, which left "
            "56 rows holding two different people. **Realign history** fixes it "
            "losslessly — it re-lays the same names so every row is one person "
            "and refuses to write unless every column's name set comes out "
            "identical."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1w_KWAmlLfMR4kceaJmz_kyahnVslStTquVkVydysXTE/edit"
                      "?gid=601599943#gid=601599943"),
        "assignees": ["Lucy 1"],
        # Needs the warm ownerville/Tableau session, which lives on the runner.
        "run_machine": "Lucy 1",
        "run_rerun_id": "att_owners_list",
        "schedule": {
            "frequency": "weekly",
            "day": "Friday",
            "time": "8:00 AM",
            "estimated_minutes": 4,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ ATT Owners List filled — new owners marked yellow, non-sellers red, note posted in #revision-emails.",
            "message_failed": "❌ Run failed. Check the log above, fix the issue, then run again.",
        },
        "actions": [
            {
                "label": "Run the week",
                "icon": "▶",
                "primary": True,
                "help": "Fills last week's column on the REAL tab, adds new owners to the Country Sales Board, and posts the summary in #revision-emails.",
                "module": "automations.att_owners_list.run",
                "args_fn": lambda: ["--post"],
            },
            {
                "label": "Preview (no writes, no post)",
                "icon": "👁",
                "help": "Same Tableau pull, but prints the planned column and the Slack message instead of writing or sending. Safe any time.",
                "module": "automations.att_owners_list.run",
                "args_fn": lambda: ["--dry-run"],
            },
            {
                "label": "Run on a sandbox copy",
                "icon": "🧪",
                "help": "Duplicates the tab to 'ATT owners list (sandbox)' (created on first use) and writes there instead, plus the sandbox Country Sales Board. Still only prints the Slack message.",
                "module": "automations.att_owners_list.run",
                "args_fn": lambda: ["--sandbox"],
            },
            {
                "label": "Realign history (one-off)",
                "icon": "🩹",
                "help": "Re-lays the whole tab so every row is ONE person, fixing the 4/19-4/26 paste damage. Backs up to output/ first and refuses if any column's name set would change.",
                "module": "automations.att_owners_list.run",
                "args_fn": lambda: ["--rebuild", "--overwrite"],
            },
        ],
    },
    {
        "id": "sci-campaigns",
        "name": "SCI Campaigns",
        "creator": "Eve & Claude",
        "emoji": "📡",
        "color": "#B91C1C",
        "category": "📊 Metrics",
        "description": "Fills the SCI Campaigns tab from Adriana Nowrouzi's weekly 'Residential Telecom Tracker – RANKED' email — one column per week ending, 13 campaign rows. Writes the REAL tab and posts a 'SCI Campaigns - WE M/D Complete' note in #l10-alphalete (tagging Raf & Maud) when the week lands.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Fills the SCI Campaigns tab from Adriana's weekly **'Residential "
            "Telecom Tracker – RANKED'** email — one column per week-ending, all "
            "**13 campaign rows** (pulled from the email's two PDFs). When a week "
            "lands it posts **'SCI Campaigns - WE M/D Complete'** in "
            "**#l10-alphalete** and tags **Raf & Maud** in a reply (moved off the "
            "group DM at Raf's request, 2026-08-04).\n\n"
            "WHEN IT RUNS\n"
            "**Friday, Saturday & Sunday.** It reads the week off the email "
            "subject and fills any tracker week not yet on the tab — so a late "
            "email heals itself on the next run, and re-running is safe. Sunday "
            "is there because Adriana's send has twice landed on one."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E/edit"
                      "?gid=1118523233#gid=1118523233"),
        "assignees": ["Lucy 1"],
        # Week-grid blue 'scanned' pill wording: this card's scan is an inbox
        # check for Adriana's tracker email, so an empty scan means no new email
        # (either none arrived or every week it holds is already on the tab).
        "scan_empty_label": "no new email",
        # The 'complete' note posts to #l10-alphalete as Lucy via the xoxp user
        # token, which on the mini IS Lucy — so the run has to happen there or the
        # post lands under whoever clicked Run instead.
        "run_machine": "Lucy 1",
        "run_rerun_id": "sci_campaigns",
        "schedule": {
            "frequency": "weekly",
            # Fri + Sat + Sun: a late send gets two more shots. Sunday added
            # 2026-07-31 — WE 6.27 arrived Sun 7/5 and WE 7.18 Sun 7/26, and a
            # Fri+Sat cadence can't see either until the NEXT Friday.
            "weekdays": [4, 5, 6],
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 3,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ SCI Campaigns filled — every tracker week in the inbox is on the tab.",
            "message_failed": "❌ Run failed. Check the log above — a missing PDF attachment is the usual cause.",
        },
        "actions": [
            {
                "label": "Run Weekly Fill",
                "icon": "▶",
                "primary": True,
                "help": "Fills every tracker week not yet on the real tab, then posts 'SCI Campaigns - WE M/D Complete' in #l10-alphalete and tags Raf & Maud in a reply. Safe to re-run — already-filled weeks are skipped and no note is posted for them.",
                "module": "automations.sci_campaigns.run",
                "args_fn": lambda: ["--real", "--i-mean-it", "--notify"],
            },
            {
                "label": "What's in the inbox?",
                "icon": "📥",
                "help": "Lists every tracker week Adriana has sent, the tab column it maps to, and whether it's filled yet.",
                "module": "automations.sci_campaigns.run",
                "args_fn": lambda: ["--real", "--i-mean-it", "--list"],
            },
        ],
    },
    {
        "id": "dd-bulletin",
        # Thursday's bulletin, so it sits directly before the Friday Override
        # Bulletin — which in turn stays adjacent to the PNL card below it.
        "name": "DD Bulletin → #alphalete-sales + #alphalete-lvl1-chat",
        "creator": "Megan & Claude",
        "emoji": "\U0001F3C6",
        # Same gold as the Override Bulletin — they are the same artwork family.
        "color": "#B45309",
        "category": "\U0001F4CA Metrics",
        "description": "Builds the weekly two-page Organization Bulletin from the Org DDs Ongoing Report — the ORG. TOTAL DD headline, the Alphalete Organizational Leaders podium, average DD, active owners, and the full by-ICD breakdown — with the week's Credico direct deposits folded in.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Builds the weekly two-page Org DD Bulletin from the **Org DDs "
            "Ongoing Report** — the ORG TOTAL DD headline, the leader podium, "
            "average DD, active owners, and the by-ICD breakdown, with each "
            "owner's **Credico** deposits folded in. The build itself only "
            "*reads* the tab; anyone outside the org total is still shown with "
            "the reason.\n\n"
            "FILLS THE TAB FIRST\n"
            "As of **8/6** two upstream steps write the tab automatically each "
            "Thursday — no more VA hand-fill: one opens the new week-ending "
            "column, the next fills every active owner's DD from our Tableau "
            "pull (Credico folded in). The bulletin then builds off that column.\n\n"
            "WHEN IT RUNS\n"
            "**Thursday mornings.** The tab fills by 10am CST; the review link "
            "posts to **#revision-emails** at **10:30am CST**, and the send goes "
            "out on the next pass after Evelyn's ✅ (it re-checks every 25 "
            "minutes until **1:00pm CST**).\n\n"
            "WHERE IT GOES\n"
            "Slack: **#alphalete-sales** and **#alphalete-lvl1-chat**. "
            "Email (the PNG pages, from "
            "alphaletereporting@gmail.com): the **Alphalete Org Owners** and "
            "**Bulletins** contact groups.\n\n"
            "SAFETY\n"
            "Nothing sends on its own — building and sending are separate steps. "
            "It **refuses to send** while any number on the page is known wrong."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E/edit"
                      "?gid=423082205#gid=423082205"),
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "dd_bulletin",
        "self_scheduled": True,
        # Two-phase pill: PURPLE once the review link is posted for Evelyn, GREEN
        # once she approves and it emails. Modelled as daily_runs:2 (like BG Check
        # Sync) — BOTH phases publish success under the SAME card id, so 1 success
        # = 1/2 (purple, "posted, waiting on the ✅") and 2 = green. A Thursday
        # that ends unapproved stays on the miss colours, not a false green. Same-day window, so
        # the per-day count is correct. daily_runs (not `phases`) because a chain
        # of two DIFFERENT ids auto-registers a phantom library card for the
        # second id. (Megan 2026-08-07)
        "daily_runs": 2,
        # The pass still owed after 1/2 is Evelyn's ✅, not a machine — so the
        # mid state shows PURPLE "awaiting ✅" like the phased review-gated
        # cards, not the orange work-in-progress ramp. (Megan 2026-08-20)
        "approval_final_run": True,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [3],   # Thursday (Mon=0 … Thu=3)
            # First LaunchAgent pass (com.alphalete.dd-bulletin-thu). The send
            # itself lands after Evelyn's ✅, re-checked q25m until 1:00pm CT.
            "time": "10:30 AM",
            "estimated_minutes": 3,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Both bulletin pages built. Check anything flagged above before it goes out.",
            "message_failed": "❌ Build failed. Check the log above, then run again.",
        },
        "actions": [
            {
                "label": "Build Both Pages",
                "icon": "\U0001F5BC",
                "primary": True,
                "help": "Reads the DD tab and the leader lists, folds in Credico, and renders both bulletin pages. Sends nothing and writes to no tab.",
                "module": "automations.override_bulletin.dd_build",
                "args_fn": lambda: ["--png"],
            },
            {
                "label": "Preview the Send (no send)",
                "icon": "\U0001F4E7",
                "primary": False,
                "help": "Builds both pages, then shows the subject line, the three Slack channels and every email address it would go to. Sends nothing.",
                "module": "automations.override_bulletin.send",
                "args_fn": lambda: ["--dd"],
            },
            {
                "label": "Check the Numbers Only",
                "icon": "\U0001F50E",
                "primary": False,
                "help": "Prints the headline, every leader's figure against the one the bulletin published, and everything tracked outside the total. No images, no sending.",
                "module": "automations.override_bulletin.dd_data",
                "args_fn": lambda: [],
            },
            {
                "label": "Post for Eve's Approval",
                "icon": "\U0001F4E4",
                "primary": False,
                "help": "Builds both pages + the PDF and posts the link in #revision-emails, @-mentioning Eve. Sends NOTHING to the org — it waits for her ✅.",
                "module": "automations.override_bulletin.review_gate",
                "args_fn": lambda: ["--post"],
            },
            {
                "label": "Send Now (after Eve's \u2705)",
                "icon": "\U0001F680",
                "primary": False,
                "help": "Checks for Eve's checkmark and, if it's there, sends the full distro. Does nothing until she has approved.",
                "module": "automations.override_bulletin.review_gate",
                "args_fn": lambda: ["--check", "--send", "--distro"],
            },
            {
                "label": "Get This Week's Credico",
                "icon": "⬇",
                "primary": False,
                "help": "Downloads this week's Credico Fee Report files on Lucy 1 so the bulletin can include them. Read-only on Credico's side.",
                "module": "automations.credico.report",
                "args_fn": lambda: ["--fetch"],
            },
        ],
    },
    {
        "id": "override-bulletin",
        # Sits directly before the PNL card: the bulletin goes out first, then
        # PNL for the Office posts right after (same Friday 10am slot, Lucy 1).
        "name": "Override Bulletin \u2192 #alphalete-sales + #alphalete-lvl1-chat",
        "creator": "Megan & Claude",
        "emoji": "\U0001F3C6",
        # Gold \u2014 matches the black/gold bulletin artwork.
        "color": "#B45309",
        "category": "\U0001F4CA Metrics",
        "description": "Fills the Org Overrides Ongoing Report from the override sources, then renders the black/gold Override Bulletin (top-5 leader cards + the two override tables). GATED: Lucy posts the week's link in #revision-emails and it goes to the full org only after Eve approves it with a \u2705.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Assembles each **active ICD's** weekly override \u2014 regular + "
            "captain/special, pulled from five sources \u2014 and renders the "
            "black/gold bulletin from OUR own fill (the sandbox copy tab), not "
            "the VA's live tab.\n\n"
            "WHEN IT RUNS\n"
            "**Fridays ~10am CST** for the week that just ended: the fill runs "
            "first, then the review gate posts the link.\n\n"
            "SENDING (Eve approves \u2014 mirrors the DD bulletin)\n"
            "Lucy posts the week's bulletin link in **#revision-emails** and "
            "@-mentions Eve. **Nothing goes out until Eve reacts "
            ":white_check_mark:** \u2014 then it posts to **#alphalete-sales + "
            "#alphalete-lvl1-chat** and emails both contact groups "
            "(Owners/Bulletins). It **holds** if the week isn't filled yet and "
            "**never double-sends**. A checkmark from anyone but Eve does "
            "nothing.\n\n"
            "IF THE NUMBERS ARE CORRECTED after the link went out, "
            "`override_gate.py --refresh` rebuilds the PDF in place on the SAME "
            "link \u2014 no second post. A gap (a captain/program figure not "
            "sourced yet) is shown in the post as a heads-up, not a blocker: it "
            "still sends, matching the VA, and flags the gap to "
            "#claudecorrections."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E/edit?gid=930186902#gid=930186902"),
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "override_bulletin",
        "self_scheduled": True,
        # Two-phase pill (mirrors the DD bulletin): PURPLE once the review link is
        # posted for Eve, GREEN once she approves and it sends. Modelled as
        # daily_runs:2 — BOTH the post pass and the send pass publish success under
        # THIS card's id, so 1 success = 1/2 (purple, "posted, waiting on the ✅")
        # and 2 = green. A week that is never approved stays on the miss colours,
        # not a false green. daily_runs (not `phases`) so no phantom sub-card is auto-created.
        # (Megan 2026-08-07)
        "daily_runs": 2,
        # 1/2 = posted, waiting on Eve's ✅ → PURPLE, same as the DD bulletin.
        "approval_final_run": True,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [4],   # Friday (Mon=0 \u2026 Fri=4)
            "time": "10:00 AM",
            "estimated_minutes": 6,
        },
        "checklist": [],
        "post_run": {
            "message_success": "\u2705 Override numbers assembled. Check the week filled + anyone listed as not found before it goes out.",
            "message_failed": "\u274c Run failed. Check the log above, then run again.",
        },
        "actions": [
            {
                "label": "Fill This Week's Numbers",
                "icon": "\u25B6",
                "primary": True,
                "help": "Writes the assembled numbers into the 'Org Overrides Ongoing Report' tab. Do this first.",
                "module": "automations.override_bulletin.run",
                "args_fn": lambda: ["--write"],
            },
            {
                "label": "Post for Eve's Approval",
                "icon": "\U0001F4E4",
                "primary": False,
                "help": "Builds the bulletin PDF and posts the link in #revision-emails, @-mentioning Eve. Sends NOTHING to the org \u2014 it waits for her \u2705. Holds if the week isn't filled yet.",
                "module": "automations.override_bulletin.override_gate",
                "args_fn": lambda: ["--post"],
            },
            {
                "label": "Send Now (after Eve's \u2705)",
                "icon": "\U0001F680",
                "primary": False,
                "help": "Checks for Eve's checkmark and, if it's there, sends the full distro: #alphalete-sales + #rafs-office-recruiting-11280 + both contact groups. Does nothing until she has approved.",
                "module": "automations.override_bulletin.override_gate",
                "args_fn": lambda: ["--check", "--send", "--distro"],
            },
            {
                "label": "Preview PDF (no post, no send)",
                "icon": "\U0001F50E",
                "primary": False,
                "help": "Builds the bulletin page + PDF and stops. Nothing uploaded, posted, or emailed \u2014 safe to run any time to eyeball the numbers.",
                "module": "automations.override_bulletin.override_gate",
                "args_fn": lambda: ["--pdf-only"],
            },
        ],
    },
    {
        "id": "pnl-office",
        # Two destination channels; tile appends "· 10:00 AM CST".
        "name": "PNL for the Office → #top-leaders + #alphalete-lvl1-chat",
        "creator": "Megan",
        "emoji": "📸",
        "color": "#16A34A",
        "category": "📊 Metrics",
        "description": "Posts the weekly office P&L summary (Total Loss – Reps, Total Loss – Other, Total Profit, Gross Profit) to #top-leaders-alphalete-org and #alphalete-lvl1-chat as Lucy, for the previous fully completed week.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Posts a screenshot of the office **P&L summary** (Total Loss – "
            "Reps, Total Loss – Other, Total Profit, and the TOTAL) for the "
            "previous completed week to **#top-leaders-alphalete-org** and "
            "**#alphalete-lvl1-chat** as Lucy. Once per week.\n\n"
            "WHEN IT RUNS\n"
            "**Fridays 10am CST** — it holds and retries until the week's "
            "numbers are in, so it never posts an empty P&L."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4/edit"
                      "?gid=1537448816#gid=1537448816"),
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "pnl_office",
        "self_scheduled": True,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [4],   # Friday (Mon=0 … Fri=4) — surfaces on Friday's tile
            "time": "10:00 AM",
            "estimated_minutes": 2,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ PNL for the Office posted to #top-leaders-alphalete-org + #alphalete-lvl1-chat.",
            "message_failed": "❌ Run failed. Check the log above, then run again.",
        },
        "actions": [
            {
                "label": "Post Now",
                "icon": "▶",
                "primary": True,
                "help": "Builds the previous completed week's P&L image and POSTS it to both channels as Lucy.",
                "module": "automations.pnl_office.run",
                "args_fn": lambda: ["--post"],
            },
        ],
    },
    {
        "id": "vantura-slack-sales",
        # The tile appends "· 5:00 AM CST" from `schedule`; the evening passes
        # are spelled out in the breakdown.
        "name": "Sales Board Fill ← #alphalete-gp-sales",
        "creator": "Megan",
        "emoji": "⚡",
        "color": "#F59E0B",
        # 📊 Metrics (not Ops) so it lands in ⏰ TIME SET REPORTS.
        "category": "📊 Metrics",
        "description": "Counts every BOX, AT&T (NDS) and Verizon sale the reps post in #alphalete-gp-sales and fills the day column on each campaign's Vantura board tab — the hand-count the VA used to do each morning.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Reads the sales reps post in **#alphalete-gp-sales** — counting "
            "**BOX, AT&T (NDS) and Verizon** per rep — and fills that day's "
            "column on each campaign's board tab (**BOX / NDS / Verizon Sales "
            "Board**). This feeds the 5:10am Sales Boards post, so it has to "
            "fill the board first.\n\n"
            "WHEN IT RUNS\n"
            "**Every hour 4–9pm** (board stays live through the evening), then "
            "a **5am** close-out sweep. Every pass recounts the whole day, so "
            "late / next-morning posts get picked up on their own.\n\n"
            "SAFETY\n"
            "Only ever **raises** a rep's count (never lowers), only writes "
            "reps who actually posted, and never touches the **TOTAL** rows. "
            "Anything that doesn't add up is **flagged**, not guessed."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY/edit?gid=1898586497#gid=1898586497"),
        # Lucy 2 — #alphalete-gp-sales is Carlos's channel and it's his board.
        "assignees": ["Lucy 2"],
        "run_machine": "Lucy 2",
        "run_rerun_id": "vantura_slack_sales",
        "self_scheduled": True,
        # Fires 7x a day (5:00am + hourly 4:00-9:00pm). Without this the tile
        # would go green on the 5am pass with all six evening passes still to
        # come — and an evening the board never got filled would look identical
        # to a good day. Amber "N/7" until the 9pm pass lands.
        "daily_runs": 7,
        "schedule": {
            "frequency": "daily",
            # Sortable START of the day's passes; time_label carries the real
            # cadence, since a bare "5:00 AM" reads as if it fires once.
            "time": "5:00 AM",
            "time_label": "5 AM + 4–9 PM hourly CST",
            # Measured on Lucy 2: ~3s end to end (Slack read + sheet write).
            "estimated_minutes": 2,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Sales Board filled from #alphalete-gp-sales.",
            "message_failed": "❌ Run failed. Check the log above, then run again.",
        },
        "actions": [
            {
                "label": "Fill the Board",
                "icon": "▶",
                "primary": True,
                "help": "Counts today's posts (or yesterday's, before 10am) and writes the day column on the Sales Board.",
                "module": "automations.vantura_slack_sales.run",
                "args_fn": lambda: ["--fill", "--yes"],
            },
            # No secondary actions on purpose — the "⚙️ More actions" expander
            # only renders when one exists, so the card stays a single button
            # (Megan 2026-07-18). Preview is still available via
            # `python -m automations.vantura_slack_sales.run --fill` (no --yes).
        ],
    },
    {
        "id": "sales-boards",
        # Channel in the name; the tile appends "· 5:10 AM CST" from `schedule`.
        "name": "Sales Boards → #alphalete-gp-sales",
        "creator": "Megan",
        "emoji": "📸",
        "color": "#7C3AED",
        # 📊 Metrics (not Ops) so it lands in ⏰ TIME SET REPORTS.
        "category": "📊 Metrics",
        "description": "Posts the daily Vantura Production thread as Lucy to #alphalete-gp-sales AND #a-players-b2b — the program Sales Boards (B2B, BOX) the VA used to post by hand each morning, two images each. The A-Players copy also carries the Zero Streak callout.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Posts a dated **Vantura Production** thread each morning with the "
            "**B2B and BOX Sales Boards** (two images each), as Lucy — "
            "to **#alphalete-gp-sales** and **#a-players-b2b**. The A-Players "
            "copy also gets a **Zero Streak** callout (reps on a 0-sales "
            "streak, up to 7 days); that never posts to #alphalete-gp-sales.\n\n"
            "WHEN IT RUNS\n"
            "**Every day at 5:10am CST**, right after the Sales Board fill. It "
            "won't post the wrong week — it holds and retries until the board "
            "shows the right week, and never double-posts."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY/edit"
                      "?gid=1898586497#gid=1898586497"),
        # Lucy 2 (Carlos's machine — #alphalete-gp-sales is his channel). The
        # Lucy Slack token was installed + verified there 2026-07-18, so the
        # earlier "runs on Lucy 1, no token" workaround is retired.
        "assignees": ["Lucy 2"],
        "run_machine": "Lucy 2",
        "run_rerun_id": "sales_boards",
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            "time": "5:10 AM",
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Sales Boards posted to #alphalete-gp-sales + #a-players-b2b.",
            "message_failed": "❌ Run failed. Check the log above, then run again.",
        },
        "actions": [
            {
                "label": "Post Now",
                "icon": "▶",
                "primary": True,
                "help": "Builds every image and POSTS today's thread to #alphalete-gp-sales and #a-players-b2b as Lucy.",
                "module": "automations.sales_boards.run",
                "args_fn": lambda: ["--post"],
            },
        ],
    },
    {
        "id": "box-order-log",
        # Channels in the name; the tile appends "· 7:00 AM CST" from `schedule`.
        "name": "BOX Order Log → #alphalete-gp-sales + #a-players-b2b",
        "creator": "Megan",
        "emoji": "📦",
        "color": "#0EA5E9",
        "category": "📊 Metrics",
        "description": "Carlos's B2B counterpart to Raf's Fiber order log — keeps a rolling 6-week log on the Vantura Master Sales Board and posts the daily workbook + payout image + pending-orders worklist + Box Tier Bonus Rep Level board to #alphalete-gp-sales AND #a-players-b2b.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Pulls Carlos's **Box Order Log** Tableau view and collapses "
            "it — the export gives one row per *status change*, not one per "
            "sale, so a single deal shows up 3-4 times as it moves.\n"
            "**•** Updates the **Lucy Box Order Log** tab on the Vantura "
            "Master Sales Board.\n"
            "**•** Posts one dated thread to **#alphalete-gp-sales** AND "
            "**#a-players-b2b** — each channel gets its own thread — carrying "
            "the workbook, a payout image showing last week and this week, a "
            "**Pending Orders** image, and the **Box Tier Bonus Rep Level** "
            "board from Tableau, which shows where each of Carlos's reps "
            "lands on the tier ladder this week (Carlos, 2026-08-15).\n"
            "**•** **Pending Orders** (Carlos, 2026-08-25) is the workbook's "
            "pending tab as a picture — every deal still open, grouped by "
            "rep, with what has to happen next on each one, so nobody has to "
            "open the spreadsheet to work the list.\n\n"
            "EMAILED COPIES (per owner)\n"
            "**•** **Roshan Amin Ahmad** and **Abel Draper** each get their "
            "**own office's** BOX order log **by email** (not Slack) — their "
            "production only, same 7-8am window, and it also fills their own "
            "metrics sheet. They get the **same three artifacts** Carlos's "
            "thread carries: workbook, payout image, pending orders.\n\n"
            "WHEN IT RUNS\n"
            "**Twice a day, 7:00am and 8:30am CST.** "
            "**Only the 7:00 run posts** — 8:30 just refreshes the sheet. If "
            "the 7:00 run fails before posting, 8:30 posts instead, so there "
            "is always exactly one post a day.\n\n"
            "TWO DATES, ON PURPOSE\n"
            "**•** The **log** is grouped by the week a deal was **sold**.\n"
            "**•** The **payout** is grouped by the week the supplier "
            "**accepted** it — that's the week it pays. The two will not "
            "match, and that's correct.\n\n"
            "READING THE PAYOUT IMAGE\n"
            "**•** **Accepted by Supplier** and **Cancelled** are that "
            "week's figures. **Still Open** is not — it's every deal of that "
            "rep's still waiting on acceptance, whatever week it sold, so it "
            "reads the same in both tables.\n"
            "**•** **Submitted to Supplier** (Carlos, 2026-08-25) is a "
            "**slice of Still Open**, not a column beside it — a submitted "
            "deal is counted in **both**. The columns are not meant to add "
            "up.\n\n"
            "SAFETY GATES\n"
            "**•** The sheet is **merged, never overwritten** — the Tableau "
            "view only reaches back ~44 days, so a straight rewrite would "
            "silently drop the oldest week.\n"
            "**•** Refuses to run if the pull comes back empty, rather than "
            "blanking the tab.\n"
            "**•** The **Box Tier Bonus Rep Level** board is sliced to "
            "Carlos's office, which is also what keeps it to one readable "
            "image — the full board (every office) is too tall and Tableau "
            "cuts it off mid-row.\n\n"
            "IF SOMETHING FAILS, SLACK HEARS ABOUT IT\n"
            "Every failure lands in **#claudecorrections-and-requests**, "
            "because all of them look fine from the channel:\n"
            "**•** The tier board missing, or grown too tall to fit in one "
            "image — the log still posts, the gap is flagged.\n"
            "**•** One channel posting and the other not.\n"
            "**•** A capped Tableau pull — the post is suppressed rather than "
            "sent with numbers that undercount.\n"
            "**•** The whole run dying (pull, workbook, timeout) on the "
            "**8:30** pass, meaning no thread at all that day. A 7:00 failure "
            "stays quiet on purpose — that's what the 8:30 fallback is for."
        ),
        # Deep-links to the 'Lucy Box Order Log' tab this run writes to.
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY/edit"
                      "?gid=211356769#gid=211356769"),
        "assignees": ["Lucy 2"],
        "run_machine": "Lucy 2",
        "run_rerun_id": "box_order_log",
        "self_scheduled": True,
        # Fires 2x a day (7:00 + 8:30). The tile stays amber after the 7:00
        # pass and only turns green once 8:30 lands — otherwise it would read
        # "done for the day" at 7am with a pass still to come. Both runs
        # report themselves via automations.shared.hub_activity; without that
        # a launchd run is invisible to the Hub and nothing would count.
        "daily_runs": 2,
        "schedule": {
            "frequency": "daily",
            # Runs TWICE (7:00 + 8:30). time_label carries both on the tile;
            # `time` stays the sortable 7:00 start so it still orders first.
            "time": "7:00 AM",
            "time_label": "7 AM + 8:30 AM CST",
            # Measured on Lucy 2: was 83s/89s; a posting run is ~2m45s since it
            # also captures the tier board and posts a second channel (timed
            # 2026-08-15). Sheet-only passes are still the shorter ones.
            "estimated_minutes": 3,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ BOX Order Log updated.",
            "message_failed": "❌ Run failed. Check the log above, then run again.",
        },
        # The primary button is the SAFE one on purpose — a mis-click on a
        # card whose other action posts into both of Carlos's channels
        # shouldn't be able to post. Both full-run and sheet-only also sit
        # under More actions so either can be picked deliberately.
        "actions": [
            {
                "label": "Update Sheet",
                "icon": "▶",
                "primary": True,
                "help": "Pulls Tableau and refreshes the rolling 6-week log on "
                        "the Vantura board. Does NOT post to Slack.",
                "module": "automations.box_order_log.run",
                "args_fn": lambda: ["--sheet", "--xlsx"],
            },
            {
                "label": "Full run — update sheet + post to Slack",
                "icon": "📣",
                "help": "Everything the 7:00am run does: refreshes the "
                        "6-week log on the sheet, then posts today's thread "
                        "(workbook + payout image + pending orders + Box Tier "
                        "Bonus Rep Level board) to #alphalete-gp-sales AND "
                        "#a-players-b2b.",
                "module": "automations.box_order_log.run",
                "args_fn": lambda: ["--sheet", "--xlsx", "--post"],
            },
        ],
    },
    {
        "id": "box-order-log-per-office",
        # Channels come from each office's registry row; the tile appends
        # "· 7:00 AM CST" from `schedule`.
        "name": "BOX Order Log (per office) → each Box office's own channel",
        "creator": "Megan",
        "emoji": "📦",
        "color": "#0EA5E9",
        "category": "📊 Metrics",
        "description": "The BOX order log for every ONBOARDED Box office that is not Carlos — one Slack thread per office in that office's own channel, carrying only that office's production: workbook, payout image, pending orders and the Box Tier Bonus board. First office: Ryan McSpadden → #highline-b2b-box-sales (2026-10-09).",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Pulls the TEAM **Box Order Log** view (every Box owner "
            "org-wide) ONCE, then slices it to each enrolled office's exact "
            "Tableau **Owner & Office** name — an office that is not in the "
            "export gets nothing, never another office's numbers.\n"
            "**•** Writes the rolling 6-week **Lucy Box Order Log** tab on that "
            "office's OWN metrics sheet.\n"
            "**•** Posts one dated **Box Metrics** thread in the office's own "
            "channel: workbook, payout image (last week + this week), "
            "**Pending Orders**, and the **Box Tier Bonus Rep Level** board.\n\n"
            "WHO GETS IT\n"
            "Any office whose Metrics Onboarding row enrols **Box Order Log**, "
            "**Accepted by Supplier** or **Box Tier Bonus** "
            "(automations/b2b_metrics/onboarded_offices.json). Carlos's own "
            "log is the separate **BOX Order Log** card; Roshan and Abel get "
            "theirs by email.\n\n"
            "WHEN IT RUNS\n"
            "**Twice a day, 7:00am and 8:30am CST, on Lucy 1** (the mini — the "
            "only machine whose Tableau session sees every Box owner). The "
            "7:00 pass waits for a fresh Box extract and posts; if the extract "
            "is late, 8:30 posts instead. Exactly one thread per office per "
            "day.\n\n"
            "IF SOMETHING FAILS\n"
            "A thread that does not land files under this card's own id in "
            "**#claudecorrections-and-requests**, separately from Carlos's."
        ),
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "box_order_log_per_office",
        "self_scheduled": True,
        # 7:00 + 8:30 both report via hub_activity (run._report_to_hub, under
        # box-order-log-per-office when --owner-office is set).
        "daily_runs": 2,
        "schedule": {
            "frequency": "daily",
            "time": "7:00 AM",
            "time_label": "7 AM + 8:30 AM CST",
            "estimated_minutes": 4,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Per-office BOX Order Log threads posted.",
            "message_failed": "❌ Run failed. Check the log above, then run again.",
        },
        "actions": [
            {
                "label": "Dry run — build, post nothing",
                "icon": "▶",
                "primary": True,
                "help": "Pulls the team view and builds every enrolled office's "
                        "workbook + images. Does NOT post to Slack.",
                "module": "automations.box_order_log.per_office",
                "args_fn": lambda: [],
            },
            {
                "label": "Full run — post each office's thread",
                "icon": "📣",
                "help": "Everything the 7:00am run does: writes each office's "
                        "sheet and posts today's thread in each office's own "
                        "channel.",
                "module": "automations.box_order_log.per_office",
                "args_fn": lambda: ["--post"],
            },
        ],
    },
    {
        "id": "brand-health-audit",
        # No cadence in the name — self_scheduled, so the tile appends
        # "· 12:00 PM CST" itself (it read "(12 CST Daily) · 12:00 PM CST").
        # NBSPs keep the title from wrapping mid-phrase.
        "name": "Brand Health Audit",
        "creator": "Megan",
        "emoji": "🩺",
        "color": "#6366F1",
        "category": "🩺 Brand Health",
        "description": "Daily noon scan for Alphalete Marketing: answers Google reviews, alerts on new negative search results, logs the numbers, and every Sunday sends the rep shout-out list. No daily picture any more: the weekly LucyECO Social card (Fridays) replaced it.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Every day at **noon (Central)** on **Lucy 3**, for **Alphalete "
            "Marketing**:\n"
            "**•** **Answers Google reviews**: 4–5★ thank-yous post straight to "
            "Google; 1–3★ wait in the Slack channel for ✅ / redo.\n"
            "**•** **Alerts** on any new negative search result.\n"
            "**•** Logs the day's numbers (reviews, search, Reddit) to the sheet.\n\n"
            "THE PICTURE IS RETIRED (11/12)\n"
            "The old daily **Brand Health** picture no longer posts. The **LucyECO "
            "Social weekly card** (Fridays at noon, #alphaletesocialmedia) "
            "replaced it, with the score, how to raise it and the quick actions.\n\n"
            "REP SHOUT-OUTS (Sundays)\n"
            "Every **Sunday** it tallies the reps **named in the last 7 days "
            "of Google reviews**, one point per review, highest first, ties "
            "flagged for rock-paper-scissors. It DMs the **“Google Review WE "
            "x.x”** list to Bas + Raf + Megan and writes the names under "
            "**“Google Review S/O’s & Money!”** on the Monday ATMO print. Empty "
            "weeks post **“No New Reviews for this week”**.\n\n"
            "WHEN IT RUNS\n"
            "Its own noon timer on Lucy 3. **Run Now** here does an extra pass."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1zoRQRhvkpu7Vvw4TsC60ufja9XwpUR8hHvV7FyzezMY/edit"),
        # Runs on Lucy 3 (noon agent moved there 2026-08-22; schedule_config agrees).
        "assignees": ["Lucy 3"],
        # Self-running background job (noon launchd) — keep it out of the "due
        # today / not completed" tallies; it doesn't report completion to the Hub.
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            "time": "12:00 PM",
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Brand Health scan complete — scorecard written and any new findings alerted to Slack.",
            "message_failed": "❌ Run failed. Check the log above (usually an API key or rate-limit issue), then run again.",
        },
        "actions": [
            {
                "label": "Run Now",
                "icon": "▶",
                "primary": True,
                "help": "Run the full brand scan for Alphalete Marketing and post any new findings.",
                "module": "automations.brand_audit.run",
                "args_fn": lambda: ["--company", "Alphalete Marketing"],
            },
        ],
    },
    {
        "id": "headshot-bot",
        "name": "Headshot Bot",
        "creator": "Megan",
        "emoji": "\U0001F4F8",
        "color": "#0EA5E9",
        # \U0001F3AF Recruiting, next to blueink-docs: same workbook, same
        # weekly new-start cohort, same Slack room.
        "category": "\U0001F3AF Recruiting",
        "description": (
            "Collects new-start headshots in a Monday Slack thread, cuts each "
            "one onto a white background, uploads it to their OwnerVille "
            "profile, and ticks Headshot Photo on the OBCL tab."),
        "breakdown": (
            "WHAT IT DOES\n"
            "Every **Monday 8:30am** Lucy posts a *Headshot Submissions* "
            "thread in **#rafs-office-recruiting-11280**. "
            "Anyone replies with a photo and the person's first and last name "
            "in the same message. Within 5 minutes the bot:\n"
            "**\u2022** removes the background and crops to head-and-shoulders "
            "on pure white (1200\u00d71500), no text on the photo;\n"
            "**\u2022** posts the finished headshot back in the thread and "
            "\u2705 the submission;\n"
            "**\u2022** uploads it to that person's **OwnerVille** profile "
            "(Onboard \u2192 View Progress \u2192 Edit \u2192 Upload "
            "Documents \u2192 Save Changes);\n"
            "**\u2022** ticks **Headshot Photo** on that week's "
            "**`D2D OBCL <m.d>`** tab and tints the cell light green.\n\n"
            "WHEN IT RUNS\n"
            "The Monday post is its own 8:30am timer on Lucy 3. The processing "
            "tick runs **every 5 minutes, all week**, and also watches LAST "
            "week's thread so weekend stragglers still get handled.\n\n"
            "NAMES DON'T HAVE TO BE PERFECT\n"
            "Typos are forgiven \u2014 *Anna Griffin* finds *Ana Griffin*, "
            "*Thomes Crenshawe* finds *Thomas Crenshaw*. When two people are "
            "too close to tell apart (Ana Gonzalez vs Ana Griffin) it refuses "
            "to guess and says so instead. Whenever a typo is forgiven, the "
            "thread reply names who it actually matched.\n\n"
            "WHAT IT WILL NOT DO\n"
            "**\u2022** Overwrite a photo already on someone's OwnerVille "
            "profile \u2014 it reports *already on their profile* and leaves "
            "it.\n"
            "**\u2022** Touch anything on the OBCL tab but that one Headshot "
            "Photo cell.\n"
            "**\u2022** Process the same reply twice.\n\n"
            "WHEN SOMETHING DOESN'T FIT\n"
            "Each thread reply carries a line per step, so a miss is visible "
            "immediately: *Not found on OBCL Sheet* (nobody by that name on "
            "the tab \u2014 normal for people who aren't new starts, nothing "
            "to do), or a \u26a0\ufe0f asking for a manual OwnerVille upload. "
            "A photo posted with no name gets asked once, in the thread."),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4/edit"
                      "?gid=1430069873#gid=1430069873"),
        "assignees": ["Lucy 3"],
        # Two launchd timers of its own (the Monday post + the 5-min tick), so
        # it self-reports rather than sitting in the due-today tallies \u2014
        # same shape as blueink-docs and bg-check-sync.
        "self_scheduled": True,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [0],   # Monday post; the tick then runs all week
            "time": "8:30 AM",
            "time_label": "Raf's Office \u00b7 Mon 8:30am, then every 5 min",
            "estimated_minutes": 2,
        },
        "checklist": [],
        "post_run": {
            "message_success": "\u2705 Headshots processed \u2014 posted in the thread, uploaded to OwnerVille, and ticked on the OBCL tab.",
            "message_failed": "\u274C Run failed. Most often the OwnerVille session on Lucy 3 has gone stale \u2014 the photos still posted in Slack; re-run once the session is warm.",
        },
        "actions": [
            {
                "label": "Check for New Photos",
                "icon": "\U0001F441",
                "primary": True,
                "help": "Run one pass now instead of waiting for the 5-minute tick: process any new replies, upload them, and tick the sheet.",
                "module": "automations.headshots.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Post This Week's Thread",
                "icon": "\U0001F4E2",
                "help": "Post the Monday Headshot Submissions thread now \u2014 for a missed or deleted Monday. Will not post twice in the same week.",
                "module": "automations.headshots.weekly_thread",
                "args_fn": lambda: ["--force"],
            },
            {
                "label": "Why Was A Photo Skipped?",
                "icon": "\U0001F50D",
                "help": "Read-only: show what the bot decided about every reply in the current thread, and why. Changes nothing.",
                "module": "automations.headshots.run",
                "args_fn": lambda: ["--diag"],
            },
        ],
    },
    {
        "id": "digi-docs",
        "name": "Digi Docs",
        "creator": "Megan",
        "emoji": "\U0001F5C2️",
        "color": "#7C3AED",
        # \U0001F3AF Recruiting, next to blueink-docs and headshot-bot: same
        # workbook, same weekly new-start cohort, same Slack room.
        "category": "\U0001F3AF Recruiting",
        "description": (
            "Adds each week's new starts to OwnerVille, then generates their "
            "document bundle — which is what mails it — and tints "
            "Digi Docs on the OBCL tab."),
        "breakdown": (
            "WHAT IT DOES\n"
            "Two passes over the newest dated **`D2D OBCL <m.d>`** "
            "tab (every **chart** on it):\n"
            "**1. Add — 11:00am.** Anyone eligible who isn't in **OwnerVille** "
            "yet is added (Onboard → View Progress → + Add Sales Rep) on the "
            "**RES-AT&T** campaign. Adding **sends them the onboarding email** "
            "for that campaign, so this is a people-facing time.\n"
            "**2. Send — 45 minutes before each person's own start time.** "
            "Read from the **Start Time** column, so somebody starting at 1:00 "
            "gets their bundle at 12:15. A tick checks every 5 minutes from 6am "
            "to 4pm Central — nothing starting after 4:45 is sent — through "
            "the morning. For each rep still showing **Onboarding Documents = "
            "REQUIRED ACTION**, it opens their Digital Doc Portal, picks the "
            "**Base (Door to Door/Business to Business)** bundle type and the "
            "**Door to Door- General 1** bundle, ticks the AT&T Door to Door "
            "commission grid, and hits Generate Document. **That is the "
            "send** — OwnerVille mails the nine-document packet itself. "
            "It then ticks the background-check and drug-test attestations, "
            "sets Service to RES-ATT, saves, and tints the **Digi Docs** cell "
            "light green.\n\n"
            "WHY TWO PASSES AND NOT ONE PER PERSON\n"
            "The two live on different pages, so doing a full cycle per "
            "person pays the expensive transition once per rep instead of "
            "once. It also means that if the send pass stalls halfway, "
            "everyone still EXISTS in OwnerVille rather than the roster being "
            "half-added.\n\n"
            "WHAT IT WILL NOT DO\n"
            "**•** Tick the **Digi Docs checkbox** — ever. The tint "
            "is this automation saying *I sent it*; the tick is a person "
            "saying *this is complete*, and those are different claims.\n"
            "**•** Tint the name. Blue Ink does; this one marks only its "
            "own cell.\n"
            "**•** Send twice. Anyone not showing REQUIRED ACTION is "
            "skipped, so a re-run after a stall is quiet.\n"
            "**•** Send a half-filled contract. Every required field is "
            "read back before submitting; a blank one refuses that rep "
            "instead.\n"
            "**•** Pick a bundle from a list that grew. The Select "
            "Bundle dropdown must hold exactly one option, or the run refuses "
            "rather than guess which contract someone gets.\n\n"
            "ONBOARDING QUIZZES IS NOT AUTOMATED\n"
            "The six training and compliance courses are the rep's own "
            "coursework. Nothing here watches or ticks them — that "
            "column stays a human one.\n\n"
            "WHEN SOMETHING DOESN'T FIT\n"
            "Whoever still needs doing by hand is posted to "
            "**#rafs-office-recruiting-11280** at the end of "
            "the run, with the reason. The most common one is a rep "
            "OwnerVille can't find under any campaign."),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4/edit"
                      "?gid=1430069873#gid=1430069873"),
        "assignees": ["Lucy 3"],
        # Its own launchd timers, so it self-reports rather than sitting in the
        # due-today tallies — same shape as blueink-docs and headshot-bot.
        "self_scheduled": True,
        # ONE card, two passes (Megan 2026-08-26). The 8am add and the day's
        # sends BOTH publish success under this same card id, so 1 success = 1/2
        # (the adds are in, the sends are still coming) and 2 = green. Modelled
        # as daily_runs, NOT `phases`: a chain of two different ids
        # auto-registers a phantom library card for the second one.
        "daily_runs": 2,
        # DAILY, NOT MONDAY (Megan 2026-08-31). The card said weekly/[0] while
        # both agents on Lucy 3 fire every day — the add at 8:00 with no
        # Weekday key, the send tick every five minutes — and run.py decides
        # from the DATE WRITTEN ABOVE A CHART, not the weekday. Those dates
        # being Mondays is how the sheet gets filled in, not a rule. So a chart
        # dated for a Tuesday would run while the Hub showed nothing due, which
        # is the same blind spot as a report nobody can see never running.
        # The label still describes the normal week, because that is the honest
        # human answer to "when does this go out".
        "schedule": {
            "frequency": "daily",
            "weekdays": [0, 1, 2, 3, 4, 5, 6],
            "time": "11:00 AM",
            # NOT "Mon 8am" (Megan 2026-08-31: "these pills shouldn't all say
            # monday"). Once the card went daily that label repeated on every
            # column, so Tuesday's pill claimed Monday. The report fires on the
            # DATE WRITTEN ABOVE A CHART, so the honest label names no weekday
            # at all — 8am for the add, then each person 45 minutes before
            # their own start (30 until Megan moved Raf's to 45, 2026-12-14).
            "time_label": "Raf's Office · 11am, then 45 min before each start",
            "estimated_minutes": 25,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Digi Docs sent — bundles generated in OwnerVille, attestations ticked, and the Digi Docs cells tinted.",
            "message_failed": "❌ Run failed. Most often the OwnerVille session on Lucy 3 has gone stale — anyone already sent keeps their bundle; re-run once the session is warm and it skips them.",
        },
        "actions": [
            {
                "label": "Preview Bundles",
                "icon": "\U0001F441",
                "primary": True,
                "help": "Show who WOULD be sent to this week, and who wouldn't and why. Sends nothing.",
                "module": "automations.digi_docs.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Send Bundles Now",
                "icon": "▶",
                "help": "Add anyone missing to OwnerVille, then generate and mail this week's document bundles. Cannot be undone.",
                "module": "automations.digi_docs.run",
                "args_fn": lambda: ["--both", "--live"],
            },
            {
                "label": "Add To OwnerVille Only",
                "icon": "➕",
                "help": "Mails nobody. Adds this week's new starts to OwnerVille so they exist before the bundles go out.",
                "module": "automations.digi_docs.run",
                "args_fn": lambda: ["--add-only", "--live"],
            },
        ],
    },
    {
        "id": "slack-skool-email",
        "name": "Slack / Skool Email",
        "creator": "Megan",
        "emoji": "\U0001F4E7",
        "color": "#0EA5E9",
        # \U0001F3AF Recruiting, beside blueink-docs and headshot-bot: same
        # workbook, same weekly new-start cohort, same Slack room.
        "category": "\U0001F3AF Recruiting",
        "description": (
            "Emails this week's new starts their Slack and Skool join links "
            "the morning of orientation \u2014 BCC, from "
            "alphaletereception@gmail.com, with the Slack invite read live "
            "out of Slack so nobody has to paste it."),
        "breakdown": (
            "WHAT IT DOES\n"
            "**8:00am daily** on Lucy 1 it reads the dated "
            "**`D2D OBCL <m.d>`** tab \u2014 every **chart** on it, and "
            "Monday's has two \u2014 and emails the people whose first day "
            "is **2 days off**, read from the date above their own chart.\n"
            "**One email per start day**, from "
            "**alphaletereception@gmail.com** with that group in "
            "**BCC** \u2014 because the email names the day "
            "(\u201cat orientation on Monday, November 23\u201d), and one "
            "email can only name one. It tells them to install **Slack**, "
            "**Skool** and **TeleMapper 3**, and that their **Blueink** "
            "packet is coming separately.\n\n"
            "Nobody is mailed twice (Gmail is asked, per person, 30 days "
            "back), nobody is mailed about a day that has already passed, "
            "and a chart with no readable date gets no email at all \u2014 "
            "named in the run instead.\n\n"
            "This replaces what reception did by hand every Monday: open the "
            "checklist, copy the email column, paste it into BCC, paste last "
            "week's message, swap in a fresh Slack invite link, send.\n\n"
            "THE SLACK LINK IS FETCHED, NOT PASTED\n"
            "Slack caps an invite link at **30 days and 400 uses** and offers "
            "no API for one, so a pasted link would be a weekly chore wearing "
            "an automation's clothes. Instead the run opens Slack as **Lucy**, "
            "reads the current invite link off the workspace menu, and uses "
            "it \u2014 the same click a person makes. It **copies**, never "
            "resets: resetting mints a new link and strands anyone midway "
            "through joining.\n\n"
            "WHO DOESN'T GET IT\n"
            "Exactly who **Blue Ink** skips, read from the same module rather "
            "than a second copy of the rule \u2014 anyone whose **Final "
            "Status** says they quit, failed, were terminated, no-showed or "
            "rescheduled; a failed or adverse-action **BG Status**; or a "
            "declined **Friday Confirmation**. Someone who isn't starting "
            "shouldn't be told *see you at orientation today*.\n\n"
            "WHAT THE CHANNEL GETS\n"
            "A one-line post in "
            "**#rafs-office-recruiting-11280**, detail in the "
            "thread: how many were emailed and off which tab. If anyone was "
            "**unreachable** \u2014 nobody excluded them, the sheet just has "
            "no usable address \u2014 they are **named**, with their row, and "
            "Alisson is tagged to fix it. A clean week says "
            "nothing extra and pings nobody.\n\n"
            "WHAT IT REFUSES TO DO\n"
            "**\u2022** Send off a tab that isn't dated for **today**. The "
            "run reads the NEWEST tab, which is right every week the lineup "
            "gets built and catastrophic the week it doesn't \u2014 *newest* "
            "would be LAST week's, and people who started a week ago would be "
            "told orientation is today.\n"
            "**\u2022** Send with a missing, wrong-service or expiring "
            "link.\n"
            "**\u2022** Send from the wrong mailbox \u2014 it verifies the "
            "token really is reception's first.\n"
            "**\u2022** Send twice in a day. It checks reception's own Sent "
            "mail, so a hand-send at 7:50 stops the 8:00 run.\n"
            "**\u2022** Mail an empty cohort.\n\n"
            "WHY THERE'S NO BLUEINK LINK IN IT\n"
            "A Blueink signing URL is bound to ONE signer's packet, so a link "
            "that worked for everybody would let anyone sign as anyone. The "
            "Slack and Skool links are identical for all recipients \u2014 "
            "that is what makes a single BCC send legitimate.\n\n"
            "NO IMAGES, NO ATTACHMENTS\n"
            "Fifty-odd BCC recipients from a personal Gmail is already the "
            "shape spam filters watch, and an unexpected attachment from an "
            "address they've never seen reads as phishing to the people least "
            "equipped to tell. The links sit on the words *Slack* and *Skool*; "
            "the plain-text version spells the URLs out."),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4/edit"
                      "?gid=1430069873#gid=1430069873"),
        "assignees": ["Lucy 1"],
        # Its own Monday launchd timer (com.alphalete.slack-skool-email,
        # installed 2026-08-26), so it self-reports rather than sitting in the
        # due-today tallies -- same shape as blueink-docs.
        "self_scheduled": True,
        "schedule": {
            # DAILY SINCE 2026-11-18, weekly before that. The email goes
            # two days before somebody's own start, and a Monday start's send
            # day is the Saturday -- a Monday-only card would have shown
            # nothing due on the day it actually sends, which is the same
            # blind spot as a report nobody can see never running.
            "frequency": "daily",
            "weekdays": [0, 1, 2, 3, 4, 5, 6],
            "time": "8:00 AM",
            # No weekday in the label: it fires off the date above each
            # person's chart, so naming one would be wrong six days a week
            # (same reason as the Digi Docs card above).
            "time_label": "Raf's Office \u00b7 8:00am CST, 2 days before each start",
            "estimated_minutes": 3,
        },
        "checklist": [],
        "post_run": {
            "message_success": "\u2705 Slack + Skool links emailed to this week's new starts, summary posted to #rafs-office-recruiting-11280.",
            "message_failed": "\u274C Run failed \u2014 nothing was sent. Usual causes: this week's D2D OBCL tab hasn't been built yet, or the Slack session on Lucy 1 has expired (re-seed with `slack_invite --login` at that machine). The run says which.",
        },
        "actions": [
            {
                "label": "Preview",
                "icon": "\U0001F441",
                "primary": True,
                "help": "Show who WOULD get it, who wouldn't and why, and the exact message. Sends nothing.",
                "module": "automations.slack_skool_email.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Make A Draft",
                "icon": "\U0001F4DD",
                "help": "Sends nothing. Puts the finished email in reception's Gmail Drafts so a person can read it and press send.",
                "module": "automations.slack_skool_email.run",
                "args_fn": lambda: ["--draft"],
            },
            {
                "label": "Check Gmail + Slack",
                "icon": "\U0001FA7A",
                "help": "Preflight. Proves this machine's Gmail token works and is reception's, and that the re-send guard can read Sent mail. Sends nothing.",
                "module": "automations.slack_skool_email.run",
                "args_fn": lambda: ["--check-mailbox"],
            },
            {
                "label": "Send Now",
                "icon": "\u25B6",
                "help": "Email this week's new starts for real, then post the summary to Slack. Cannot be undone.",
                "module": "automations.slack_skool_email.run",
                "args_fn": lambda: ["--send", "--slack"],
            },
        ],
    },
    {
        "id": "blueink-docs",
        "name": "Blue Ink New Start Docs",
        "creator": "Megan",
        "emoji": "\U0001F58A\uFE0F",
        "color": "#2563EB",
        # \U0001F3AF Recruiting, next to bg-check-sync: same workbook, same
        # weekly new-start cohort, same Slack room.
        "category": "\U0001F3AF Recruiting",
        "description": (
            "Sends each week's new starts their Blue Ink onboarding packet "
            "(I-9, W-4, Direct Deposit), skips anyone who isn't starting or "
            "already has one, and posts who still needs doing by hand."),
        "breakdown": (
            "WHAT IT DOES\n"
            "Reads the newest dated **`D2D OBCL <m.d>`** tab \u2014 only the "
            "chart dated for **that week** (last week's chart is often still "
            "on the tab and is skipped; a blank row inside a chart is fine) "
            "\u2014 and sends each eligible new start their packet through the "
            "Blue Ink **web app**, then colours their **Blue Ink** cell light "
            "blue and logs the send to the **Blue Ink Log** tab.\n\n"
            "WHEN IT RUNS\n"
            "**Monday 7:30am CST** on Lucy 2, its own launchd timer. A full "
            "week takes about half an hour \u2014 roughly a minute a person.\n"
            "The **signed-status sweep** (below) runs on its own timer, 15 "
            "minutes ahead of every OBCL \u2190 OwnerVille pass: **7:45am "
            "Tue\u2013Fri**, then **1:45\u20136:45pm hourly, every day**.\n\n"
            "WHO IT SKIPS\n"
            "**\u2022** Any **Final Status** meaning they aren't starting "
            "(quit, failed BGC, terminated, no show, rescheduling).\n"
            "**\u2022** **BG Status** of Failed or Adverse Action.\n"
            "**\u2022** **Friday Confirmation** of Declined or Failed "
            "Background.\n"
            "**\u2022** Anyone who already has a packet \u2014 matched on "
            "email **and name**, whoever sent it, so a hand-send is never "
            "duplicated.\n\n"
            "GOOD TO KNOW\n"
            "**\u2022** It sends through the web app on purpose: API sends "
            "bill as **Bulk Envelopes**, capped at 50/YEAR on this plan and "
            "long spent. Web-app sends draw on the unlimited bucket.\n"
            "**\u2022** That means it needs a **browser session** on Lucy 2. "
            "When it expires the run refuses to send and says so \u2014 a "
            "human re-seeds with `session.py --login` at that machine.\n"
            "**\u2022** A **wrong email on the sheet** doesn't cause a bad "
            "send; the name check holds that person back and names them in "
            "Slack instead.\n\n"
            "THE \u201cBLUE INK\u201d COLUMN\n"
            "One cell, one colour, one fact:\n"
            "**\u2022** **Light blue** \u2014 we sent it, waiting on their "
            "signature.\n"
            "**\u2022** **Deeper blue** \u2014 they already had a packet from "
            "an earlier week (usually a rescheduled start), still waiting.\n"
            "**\u2022** **Green + ticked** \u2014 SIGNED. A box someone ticks "
            "by hand goes green too.\n"
            "**\u2022** **White** \u2014 not sent (declined, failed background, "
            "quit).\n"
            "The sweep reads Blue Ink's signed list through the API (no "
            "browser needed), ticks and greens whoever has signed, and "
            "re-applies every colour by rule each pass. It also **clears a "
            "tick Blue Ink contradicts** \u2014 ticked, but no signed packet "
            "in the last 45 days \u2014 and names everyone it clears. Two "
            "guards: if Blue Ink shows nobody on the tab signed, or more than "
            "half the ticks would clear, it treats that as a bad read and "
            "touches nothing.\n"
            "**\u2022** Google won't recolour rows a **filter** is hiding; "
            "they catch up on the first sweep after the filter comes off.\n"
            "**\u2022** If the column is missing the run says so in Slack and "
            "**still sends** \u2014 paperwork beats a marking.\n\n"
            "AFTER IT RUNS\n"
            "Posts **Blueink Status Update** to "
            "**#rafs-office-recruiting-11280**: how many went "
            "out, a bullet per person who still needs doing by hand "
            "(tagging Alisson), and a separate list of anyone "
            "held back because they **already had a packet**, with the date it "
            "was sent. The correct skips aren't listed \u2014 they'd bury the "
            "names that need acting on."),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4/edit"
                      "?gid=1430069873#gid=1430069873"),
        "assignees": ["Lucy 2"],
        # Its own Monday launchd timer, so it self-reports rather than sitting
        # in the due-today tallies \u2014 same shape as bg-check-sync.
        "self_scheduled": True,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [0],   # Monday
            "time": "7:30 AM",
            # No weekday here: the card already sits on Monday's tile, so
            # "Mon" was just noise. The office DOES need saying -- these tabs
            # are Raf's, and other offices will want their own card.
            "time_label": "Raf's Office \u00b7 7:30am CST",
            "estimated_minutes": 60,
        },
        "checklist": [],
        "post_run": {
            "message_success": "\u2705 Packets sent, Blue Ink cells marked blue, and the status summary posted to #rafs-office-recruiting-11280.",
            "message_failed": "\u274C Run failed. Usually the Blue Ink session on Lucy 2 has expired \u2014 run `lucy blueink_login --machine \"Lucy 2\"` from any computer, then sign in on Lucy 2's screen as alphaletemarketing@gmail.com. Nothing was sent.",
        },
        "actions": [
            {
                "label": "Preview",
                "icon": "\U0001F441",
                "primary": True,
                "help": "Show who WOULD be sent to this week, and who wouldn't and why. Sends nothing.",
                "module": "automations.blueink_docs.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Send Now",
                "icon": "\u25B6",
                "help": "Send this week's packets for real, then post the summary to Slack. Cannot be undone.",
                "module": "automations.blueink_docs.run",
                "args_fn": lambda: ["--send", "--slack"],
            },
            {
                "label": "Refresh Signed",
                "icon": "\u2705",
                "help": "Sends nothing. Ticks + greens the Blue Ink box for anyone who has signed, clears any tick Blue Ink contradicts, and re-applies the blue/green colours.",
                "module": "automations.blueink_docs.run",
                "args_fn": lambda: ["--sync-completed"],
            },
        ],
    },
    {
        "id": "apex-new-starts",
        "name": "New Starts \u2192 Apex",
        "creator": "Megan",
        "emoji": "\U0001F4CB",
        "color": "#0F766E",
        # \U0001F3AF Recruiting, beside blueink-docs: same weekly cohort, and
        # this is the step straight after their packet comes back signed.
        "category": "\U0001F3AF Recruiting",
        # PAUSED 2026-12-31 (Megan: "Pause it now"). Apex was rebuilt in
        # November and ignores what Fill Apex types, so nothing it does is ever
        # saved: Alisson typed every Social for a week and all of them stayed
        # on Pending. Raf's ECO machine is the path that saves.
        # Here and NOT in paused_reports: the same-day Apex job logs under this
        # id too, and that list would hide its failures as well.
        # To bring it back: drop "paused", restore confirm_before from git, and
        # rename the parked nudge in schedule_config.
        "paused": ("Paused 2026-12-31 (Megan) \u2014 Fill Apex can't save in "
                   "the new Apex. Raf's ECO machine adds the new starts "
                   "instead."),
        "description": (
            "\u23F8 PAUSED \u2014 don't use this. Apex no longer saves what "
            "it types. Raf's ECO machine adds the new starts instead, Socials "
            "included. What it used to do: "
            "Takes everyone in the sales board's 'New Starts/Raf' box who "
            "wasn't terminated this week and types their Blue Ink onboarding "
            "answers into a new Apex employee record \u2014 name, address, "
            "date of birth, email, phone. You add the Social and click Save."),
        "breakdown": (
            "WHAT IT DOES\n"
            "Reads the current **`Sales Board WE <m.d>`** tab, takes the "
            "**'New Starts/Raf'** box at the bottom, and keeps everyone who is "
            "**not marked Terminated anywhere in the week**. For each of them "
            "it finds their signed **Blue Ink** packet and types the answers "
            "off their **I-9** into a fresh Apex employee record.\n\n"
            "WHEN TO RUN IT\n"
            "**Thursday or Friday.** By then the week's terminations are on "
            "the board, so the people it picks up are the ones actually "
            "staying \u2014 run it Tuesday and you add six people who are "
            "gone by Thursday. Preflight refuses any other day unless you "
            "really mean it.\n\n"
            "BEFORE YOU PRESS PLAY\n"
            "**\u2022** Be **signed into Apex** in this machine's normal "
            "Chrome. The run rides that session \u2014 it never types a "
            "password, and a login page stops it with a message saying so.\n"
            "**\u2022** Blue Ink is read through its **API key**, so nothing "
            "to open there.\n"
            "**\u2022** Press **Get this week's setup**. It checks the day "
            "and Blue Ink, reads the board and everyone's packet, and puts "
            "the week on your clipboard. It opens nothing and types "
            "nothing.\n\n"
            "WHAT IT WILL NOT DO\n"
            "**\u2022** **The Socials are typed by you**, in one table before "
            "the run starts, with each person's signed W-4 open beside it. "
            "They are held in that browser tab for that run only \u2014 never "
            "read from Blue Ink, never logged, never written to this machine "
            "or anywhere else. Close the tab and they are gone. Two people "
            "with the same number is caught and named before it will start.\n"
            "**\u2022** **It does not create anybody.** These people are "
            "already in Apex on the Pending tab, so their name, user name and "
            "email are left exactly as they are.\n"
            "**\u2022** **Direct deposit is not touched at all.** Bank "
            "details stay a hand job, on purpose.\n\n"
            "O-NA\n"
            "**O-NA** is off / not available. It is **not** a termination, so "
            "those people **are** added \u2014 and they are the ones most "
            "likely to be terminated on Monday, so they are worth a look.\n\n"
            "WHERE THE FILLING HAPPENS\n"
            "**In your own browser**, in the Apex tab you are signed into. "
            "This card reads the board and the packets and hands you the "
            "week; the **Fill Apex** bookmark does the typing, page by page, "
            "and saves each one. Apex has no API and asks for a texted code "
            "every time, so a person signs in and the filling happens inside "
            "the tab they are already looking at.\n\n"
            "IF A FIELD DOESN'T MATCH\n"
            "Apex's boxes are found by the **label you read next to them**, "
            "not by position. Anything it can't match with confidence is "
            "**not typed** \u2014 it says which field and skips that person "
            "rather than guessing. `--explore` writes the real screen's "
            "field list to `apex_screen.json`; send that back and the label "
            "list gets made exact."),
        # No "Open Sheet" button. Nobody opens the board to run this -- the
        # card reads it for them -- and it was one more thing on a card whose
        # whole point is a single click (Megan, 2026-09-13). The board is the
        # SALES BOARD workbook, 'New Starts/Raf' box on the week tab:
        # docs.google.com/spreadsheets/d/1MC9pfKryQrRtcMthUBL2hOciDCaa83U059pz0N2CmHc
        # "Megan" is NOT one of the Pack profiles (Lucy 1/2/3 + Office
        # Operations), so this card counted toward the header's due total while
        # appearing on NO profile — the Hub read 60/64 with only 1+2+0 = 3 due
        # across the Lucys, and the fourth was unreachable: the Unassigned bucket
        # only catches cards with an EMPTY assignees list, not one naming a person
        # off the roster. Office Operations is the profile for exactly this — an
        # office workflow anyone on staff can pick up (Megan 2026-09-03).
        "assignees": ["Office Operations"],
        # The pause came off 2026-09-13: the Apex typing is done and all 19
        # of WE 9.13 went through it. self_scheduled still keeps it out of the
        # due-today tallies -- nothing is late when a person decides when it
        # runs -- but it no longer wears a PAUSED badge for a report that
        # works.
        # Push-a-button by design: Apex has no API and no session this repo can
        # hold, so a person has to be signed in and at the keyboard. Not on any
        # schedule, and self_scheduled keeps it out of the due-today tallies.
        "self_scheduled": True,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [3, 4],   # Thursday / Friday
            "time": "Thu or Fri, by hand",
            "time_label": "Raf's Office \u00b7 Thu/Fri, once Apex is open",
            # Measured, not guessed: a full build is ~27 seconds. This used to
            # say 20, which the Hub shows as "~19 min left" on every action --
            # so "Get this week's setup" looked broken and got stopped
            # (Megan, 2026-09-13). The typing that follows is a person's time,
            # not a run.
            "estimated_minutes": 1,
        },
        # No checklist. Two ticks in front of a two-click job is a third
        # thing to read (Megan, 2026-09-13).
        # One question before it starts. Blue Ink it checks itself; the APEX
        # SESSION it cannot -- that check opens a real browser and can sit for
        # minutes, so it was taken off the button. Which left nothing asking at
        # all, and a run that begins without Apex signed in is a wasted one
        # (Megan, 2026-09-17: "it didn't make me confirm that blue ink and apex
        # were open and logged in on this machine before starting").
        "confirm_before": (
            "\u23F8 **This is paused. Press Stop.**\n\nApex no longer saves "
            "what Fill Apex types, so any Socials you type in would be lost. "
            "**Raf's ECO machine** adds the new starts now."),
        # Nothing to photograph: its whole output is a clipboard.
        "screenshot": False,
        # Not tracked to a schedule -- it runs when somebody wants it.
        "completable": False,
        "post_run": {
            # Nothing to run again after a clean fetch, and the next click is
            # not in the Hub at all.
            "again": False,
            # The names, on the card, each with a tick (Megan, 2026-09-17).
            "batch_picker": True,
            "show_log": "\U0001F4DC The full run log",
            # Written for a Preview button that no longer exists -- it told
            # people to look at a list that was never on the page
            # (Megan, 2026-09-13: "what list above?").
            # One line. Nothing about logs, nothing about anything "below" --
            # the next click is not in the Hub at all (Megan, 2026-09-13).
            # Says "click Copy" -- the run's own clipboard copy can land on
            # the Hub machine's clipboard, not this one (Megan, 2026-10-23).
            "message_success": "\u2705 This week's list is ready. Click \U0001F4CB Copy this week's setup below, then go to Apex and click your Fill Apex bookmark.",
            # Named the Apex login whatever had actually failed -- and two of
            # the three actions never open Apex at all.
            "message_failed": "\u274C Run failed \u2014 the log above says why. Nothing was written to Apex or to the board. If it mentions a login, sign into Apex in this machine's Chrome; if it mentions Blue Ink, the key file is missing.",
        },
        # ONE action. Preflight checks the day, Blue Ink and the Apex login
        # and then goes straight on to fetch the week -- checking and then
        # making somebody find a second button is two steps where there is one
        # job, and a "More actions" drawer for the rest was redundant
        # (Megan, 2026-09-13). Preview and the field-matcher are still there
        # from a Terminal: --preview and --dry-run.
        "actions": [
            {
                "label": "Get this week's setup",
                "icon": "\U0001F4CB",
                "primary": True,
                "help": "Checks the day and Blue Ink, then reads the New Starts box and everyone's Blue Ink packet and puts this week's setup on your clipboard. About half a minute. Then open Apex and click your Fill Apex bookmark \u2014 nothing to copy, nothing to paste.",
                "module": "automations.apex_new_starts.run",
                # No Apex check here: it opens a real browser and can sit
                # for minutes to say what the next click says instantly.
                "args_fn": lambda: ["--preflight", "--any-day",
                                    "--no-apex-check"],
            },
            {
                # The other end of the same hand-off: the panel puts the run's
                # result on the clipboard, this writes it to the OBCL. The
                # browser cannot reach a Google sheet, and nobody should be
                # re-typing what just happened (Megan, 2026-09-17).
                "label": "Mark the OBCL",
                "icon": "\u2705",
                "help": "After a run: ticks 'Added to APEX' on this week's OBCL tab for everyone who went Active, and colours the cell green for everyone it found. Reads the result the panel left on your clipboard.",
                "module": "automations.apex_new_starts.run",
                "args_fn": lambda: ["--mark-obcl"],
            },
        ],
    },
    {
        "id": "bg-check-sync",
        "name": "BG Check Sync",
        "creator": "Raf",
        "emoji": "🪪",
        "color": "#F59E0B",
        # 🎯 Recruiting (not Ops): Ops cards are routed to the OPS section, which
        # kept this out of ⏰ TIME SET REPORTS. It syncs new-hire background
        # checks, so Recruiting is the right home and it sorts at its 11:30am start.
        "category": "🎯 Recruiting",
        # Fires 2× a day (11:30am / 4pm). The tile stays amber showing "N/2"
        # until the 4pm pass lands, then turns green. TWO passes not three: the
        # nightly schedule_guard only self-heals jobs with <=2 launchd entries,
        # so a 3rd run would drop guard coverage (that caused the 7/20-22 stall).
        "daily_runs": 2,
        "description": "Reads the Sterling/First Advantage background-check emails and updates the BG Status column on both D2D OBCL tabs, corrects each new start's name to the one Sterling ran their check under — on the checklist AND in their OwnerVille profile — and posts a weekly new-starts status thread to #rafs-office-recruiting-11280.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Reads the **Sterling / First Advantage** BG-check emails (raffi127 "
            "inbox) and updates the **“BG Status : Last Checked”** column for "
            "the week's new starts on both `D2D OBCL` tabs — the rolling tab's "
            "week blocks and that week's dated tab. Then posts a weekly "
            "thread in "
            "**#rafs-office-recruiting-11280**, grouping everyone into Passed / "
            "Taken-Pending / Failed / Unperformable / Invited-not-taken (one "
            "edited-in-place reply, so the thread never grows).\n\n"
            "NAMES (added 2026-08-26)\n"
            "Applicants type their **legal** name into Sterling; the recruiter "
            "types what they were told onto the checklist. When those differ, "
            "the result never matches the row and somebody ends up emailing "
            "activations. So **Sterling's spelling wins** and gets written to "
            "**both** places:\n"
            "**•** the checklist (cols D/E), and\n"
            "**•** their **OwnerVille profile** (Sales Reps → the profile page).\n"
            "A name confirmed against a real check is **tinted green** on every "
            "tab that person appears on.\n\n"
            "WHEN IT ASKS INSTEAD\n"
            "If the two names share only a surname (“Nikki” vs Shuminique), "
            "identity is a guess — so it asks. It first checks **OwnerVille**: a "
            "profile on the same **phone or email** already carrying Sterling's "
            "name settles it with nobody involved. Only what OV can't prove is "
            "posted in that week's BG thread for **Alisson / Aisha** — "
            "✅ same person (it fixes both systems on the next pass) or "
            "❌ different person (it never asks again and flags it). No "
            "reaction changes nothing.\n\n"
            "WHEN IT RUNS\n"
            "**11:30am / 4pm CST** on the mini. Monday 11:30 starts the "
            "new week's thread.\n\n"
            "GOOD TO KNOW\n"
            "**•** **Passed** only from an explicit “Score PASS” email; "
            "forward-only (never downgrades or overwrites a hand-set status).\n"
            "**•** A **“Passed but no matching email”** flag is usually a name "
            "mismatch — compound surnames auto-match under `[fuzzy-match]`.\n"
            "**•** The OwnerVille form won't save without a **role** and the "
            "**Over 18** box, so a blank one gets **Entry Level** / ticked — "
            "never an answer somebody already gave.\n"
            "**•** Names are corrected in **every** week it updates, the one "
            "in flight included — that is the week where a mismatch blocks "
            "an activation (changed 9/22; it used to skip the current week).\n"
            "**•** Columns are found by their **header text**, per week block — "
            "the blocks don't agree with each other (older ones have no “Start "
            "Time” column at all). Insert a column and it still works; a block "
            "whose header has no BG column is **skipped, not guessed at**.\n"
            "**•** **If statuses stop moving, it won't go red.** A run that "
            "reads the wrong column still exits 0 — that's how a “Classroom” "
            "column inserted in September cost about two weeks (fixed 9/22). "
            "The tell is the run output: “N changes” near zero across a whole "
            "week, or a **skipped** line naming a tab."
        ),
        # Deep-links to the D2D OBCL tab this run updates.
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4/edit"
                      "?gid=963403896#gid=963403896"),
        "assignees": ["Lucy 1"],
        # Own launchd timer, 2x a day — hide the DUE-TODAY + schedule pills and
        # keep it out of the "due today / not completed" tallies (same as
        # rc-autoread). Cadence lives in the breakdown.
        "hide_schedule": True,
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            # Sortable START time; time_label shows the real cadence at a glance.
            "time": "11:30 AM",
            "time_label": "11:30am / 4pm CST",
            # Was 1 when this only read email. The OwnerVille pass drives a
            # browser through the rep table for anybody it hasn't checked yet,
            # so a run that meets a new cohort takes minutes; checked profiles
            # are remembered and skipped after that.
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ BG statuses synced to both D2D OBCL tabs, names matched to Sterling (checklist + OwnerVille), and the weekly Slack thread updated.",
            "message_failed": "❌ Run failed. Check the log above — usually the Gmail app password (IMAP) or Lucy not being in #rafs-office-recruiting-11280. An OwnerVille session that won't open is reported per rep, never a failed run.",
        },
        "actions": [
            {
                "label": "Run Now",
                "icon": "▶",
                "primary": True,
                "help": "Re-read the BG emails, update both tabs, match names to Sterling (checklist + OwnerVille), and refresh the Slack thread.",
                "module": "automations.bg_check_sync.run",
                "args_fn": lambda: ["--post", "--since-days", "30",
                                    "--ov", "--ov-apply"],
            },
        ],
    },
    # Raf's Loom 2026-12-05 ("new upline chat automation"): the Tuesday
    # week-one-combo group chats, made by Lucy instead of by hand.
    {
        "id": "upline-chat",
        "name": "Upline Chat",
        "creator": "Raf",
        "emoji": "\U0001F4AC",
        "color": "#2563EB",
        # Same weekly new-start cohort as the other new-start cards.
        "category": "\U0001F3AF Recruiting",
        "description": (
            "Every Tuesday at noon, Lucy makes an iMessage group for each new "
            "start marked Here on Tuesday's roll call: Raf, Bas, JD, Al, "
            "Alisson, Tiffani, the new start and their trainer, named "
            "“<First name> Upline Chat”. Lucy stays in it until Wednesday "
            "morning, posts the new start's leaders off the mind map "
            "(trainer, upline, team leader), then leaves."),
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Reads the **'New Starts/Raf'** box on this week's "
            "**`Sales Board WE <m.d>`** tab. Everyone whose **Tuesday Roll "
            "Call** says **Here**, **Hwk1C** or **Late** gets a chat.\n"
            "**•** The new start's number comes off the week's **OBCL** "
            "Phone column. The trainer comes off the box's **Trainers** "
            "column.\n"
            "**•** Opens the group with — *Welcome to the team, Macie! "
            "\U0001F389 This is your upline chat. Everyone in here is here "
            "to personally help you, so reach out anytime!* — names it "
            "**Macie Upline Chat**. Lucy stays in the chat.\n\n"
            "WEDNESDAY 9 AM\n"
            "**•** Lucy re-reads the trainer from the box and posts "
            "*Macie, meet your leaders!* with the **Trainer**, their "
            "**Upline** and the **Team leader**, all off the same tree the "
            "6am **Mind Map** draws. Then she leaves.\n"
            "**•** No trainer on the board yet → Lucy stays in and the run "
            "says so; a re-run finishes it. Posted once per chat, ever.\n\n"
            "THE TRAINER\n"
            "Added only when Lucy is **sure** of the number (one match, in "
            "the leader list or reception's Contacts). If not, or the "
            "Trainers cell is blank, the chat says *Your leader isn't in "
            "this chat yet. Support team, can you please add them? "
            "\U0001F642*\n\n"
            "WHAT IT WILL NOT DO\n"
            "**•** No number for the new start → **no chat**, and "
            "the run names them.\n"
            "**•** Off, O-NA, blank or Terminated on Tuesday "
            "→ no chat (named in the run).\n"
            "**•** Never makes the same person's chat twice.\n"
            "**•** Sends **only from Lucy 1's** iMessage, never from "
            "anyone's own Mac."),
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "upline_chat",
        "schedule": {
            "frequency": "weekly",
            "weekdays": [1],
            "time": "12:00 PM",
            "estimated_minutes": 60,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Upline chats made — anything to finish by hand is listed in the run.",
            "message_failed": "❌ Some chats weren't made. The run names who and why.",
        },
        "actions": [
            {
                "label": "Who Gets One?",
                "icon": "\U0001F440",
                "primary": True,
                "help": "Lists this week's chats, members and trainers. Sends nothing.",
                "module": "automations.upline_chat.run",
                "args_fn": lambda: ["--dry-run"],
            },
        ],
    },
    {
        "id": "new-start-followup",
        "name": "New-Start Follow-Up",
        "creator": "Raf",
        "emoji": "📣",
        "color": "#0EA5E9",
        # 🎯 Recruiting, same as BG Check Sync — it works the same new-start
        # cohort out of the same OBCL tab and posts to the same channel.
        "category": "🎯 Recruiting",
        "description": "Nudges the 2nd-round interviewers to text their Monday new starts, then posts the Sunday ✅ checklist of who sent and who didn't.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Every new start should get a text from **the person who ran their "
            "2nd-round interview** before Monday. This chases that — it reads "
            "who owes a text (**Aisha's Friday roster screenshot** in the "
            "**#rafs-office-recruiting-11280** thread) against "
            "who's replied **Sent**, and chases whoever's still out by Slack "
            "tag AND a personal iMessage that lists each new start's **name + "
            "number** (off the OBCL sheet). A leader Lucy has **no number** "
            "for gets posted in the thread @Raf @Aisha — anyone's reply with "
            "the number turns into a sent text **within the hour**. OBCL rows "
            "marked **Terminated** @Raf with a needs-a-leader count; "
            "interviewers with no Slack account are named for a manual "
            "reach-out.\n\n"
            "WHEN IT RUNS\n"
            "**Saturday 8am** — numbered roll call; **8:30am** — the texts + "
            "a reminder in **#alphalete-lvl1-chat** + the numbers-needed post; **hourly "
            "9am–6pm Sat & Sun** — number-reply scan; **Sat 1pm** — reminder "
            "tagging only who hasn't replied. **Sunday 1pm** — the numbered "
            "✅ roll-up. **Tue–Fri 9am** — the \"text the new starts you "
            "closed yesterday\" ping (both lvl-1 chats; no Monday — nobody "
            "closes Sunday — and Saturday's 8:30 reminder already covers it)."
        ),
        "assignees": ["Lucy 1"],
        # Pinned to Lucy 1 (same as bg-check-sync): that's where Lucy's Slack
        # user token, the thread state, AND Lucy's iMessage account
        # (alphaletereporting@) live — texting un-parked 2026-08-23 (Raf).
        "run_machine": "Lucy 1",
        "run_rerun_id": "new_start_followup",
        # Own launchd timers — hide the DUE-TODAY + schedule pills and keep it
        # out of the "due today" tallies, same as bg-check-sync.
        "hide_schedule": True,
        "self_scheduled": True,
        # Pill climbs as each pass lands: Saturday = 3 (roll-call 8am +
        # sat-texts 8:30 + the 1pm nudge); Sunday = the 1pm checklist;
        # Tue-Fri = the 9am group reminder. NO MONDAY (nobody closes Sunday)
        # and NO SATURDAY daily ping (sat-texts' 8:30 group reminder covers
        # it) — Raf via Megan 2026-08-23. Weekday-keyed (weekday(): Mon=0 …
        # Sun=6). Each live pass records itself via hub_publish
        # (new_start_followup -> this card).
        "daily_runs": {"1": 1, "2": 1, "3": 1, "4": 1, "5": 3, "6": 1},
        "schedule": {
            "frequency": "weekly",
            "weekdays": [1, 2, 3, 4, 5, 6],
            "time": "8:00 AM",
            # Weekday-keyed: each day's pill shows only its own times.
            "time_label": {"1": "9am CST", "2": "9am CST",
                           "3": "9am CST", "4": "9am CST",
                           "5": "8am/8:30am/1pm CST", "6": "1pm CST"},
            "estimated_minutes": 1,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Checked the new-start thread — see who's still out above.",
            "message_failed": "❌ Run failed. Usually means Aisha hasn't posted Friday's new-starts thread yet, or the Saturday @-tag roll call isn't up.",
        },
        "actions": [
            {
                "label": "Who's Sent?",
                "icon": "👀",
                "primary": True,
                "help": "Print the current checklist without posting anything to Slack.",
                "module": "automations.new_start_followup.run",
                "args_fn": lambda: ["--mode", "status"],
            },
            {
                "label": "Post Roll Call",
                "icon": "📣",
                "help": "Tag every leader who has a new start, with their count. No-ops if one is already posted.",
                "module": "automations.new_start_followup.run",
                "args_fn": lambda: ["--mode", "rollcall", "--live"],
            },
            {
                "label": "Post Reminder",
                "icon": "⏰",
                "help": "Reply in the thread tagging only the leaders who still haven't sent.",
                "module": "automations.new_start_followup.run",
                "args_fn": lambda: ["--mode", "nudge", "--when", "auto", "--live"],
            },
            {
                "label": "Post Checklist",
                "icon": "📋",
                "help": "Post the numbered ✅ roll-up to the thread.",
                "module": "automations.new_start_followup.run",
                "args_fn": lambda: ["--mode", "checklist", "--live"],
            },
            {
                "label": "Text The Leaders",
                "icon": "📱",
                "help": "iMessage every leader still owing a text + post the "
                        "lvl-1 group reminders. Only works on Lucy 1 (that's "
                        "where Lucy's iMessage lives).",
                "module": "automations.new_start_followup.run",
                "args_fn": lambda: ["--mode", "sat-texts", "--live"],
            },
            {
                "label": "Preview Texts",
                "icon": "👀",
                "help": "Show exactly who'd be texted and the message, without "
                        "sending anything.",
                "module": "automations.new_start_followup.run",
                "args_fn": lambda: ["--mode", "sat-texts"],
            },
            {
                "label": "Scan Number Replies",
                "icon": "🔁",
                "help": "Check the numbers-needed post right now instead of "
                        "waiting for the hourly scan — texts any leader whose "
                        "number just got replied. Lucy 1 only.",
                "module": "automations.new_start_followup.run",
                "args_fn": lambda: ["--mode", "number-replies", "--live"],
            },
        ],
    },
    {
        "id": "rc-autoread",
        # The name uses non-breaking spaces ( ) inside "RingCentral Auto-Read"
        # and "(Q 10 Min)" so the cadence wraps as one clean unit onto line 2 of
        # the This Week strip pill instead of breaking mid-phrase.
        "name": "RingCentral Auto-Read (Q 10 Min)",
        "creator": "Dylan",
        "emoji": "📲",
        "color": "#F59E0B",
        "category": "📲 Ops",
        "description": "Marks RingCentral SMS conversations read once they hit a known wrap-up message (installs, DirecTV/cell hand-offs, fiber reminders), leaving customer-reply threads unread.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Scans the RingCentral extension for **unread SMS** and marks a "
            "conversation read once it has reached a known **wrap-up** "
            "message. Threads where the **customer replied after** the "
            "wrap-up are left unread so a human still sees them.\n\n"
            "WHEN IT RUNS\n"
            "**Every ~10 minutes, 7 AM–midnight Central**, via a launchd "
            "timer on the Mac mini (LUCY). The **Run "
            "Now** button here triggers an extra pass any time.\n\n"
            "IF A THREAD ISN'T CLEARING\n"
            "Its wrap-up wording probably isn't in the phrase list — add the "
            "phrase to WRAP_UP_PHRASES in automations/rc_autoread/run.py."
        ),
        # No Google Sheet — RingCentral API only.
        "assignees": ["Lucy 1"],
        # Runs on its own 10-min launchd timer — hide the DUE-TODAY + schedule
        # pills on the report page (cadence is in the breakdown).
        "hide_schedule": True,
        # Self-running background job: never reports a per-day completion to the
        # Hub, so keep it out of the "due today / not completed" tallies.
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            # Runs every ~10 min across a WINDOW, so a bare "7:00 AM" reads as if
            # it fires once. time_label shows the real window at a glance (Megan
            # 2026-07-14); schedule.time stays the sortable START time so
            # _report_time_minutes still orders the card at 7am.
            "time": "7:00 AM",
            "time_label": "7am–12am CST",
            "estimated_minutes": 1,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Auto-read pass complete — wrapped-up threads marked read, customer-reply threads left unread.",
            "message_failed": "❌ Run failed. Check the log above (usually a RingCentral auth/token or rate-limit issue), then run again.",
        },
        "actions": [
            {
                "label": "Run Now",
                "icon": "▶",
                "primary": True,
                "help": "Scan the extension and mark wrapped-up threads read.",
                "module": "automations.rc_autoread.run",
                "args_fn": lambda: [],
            },
        ],
    },
    # ── Applicant Push — Resume Pushing + OAT merged into one flow ────────
    # The unified office-11580 push: batch send + OAT leftovers cleanup on ONE
    # warm real-Chrome/CDP session. Supersedes the two cards above/below
    # (resume-pushing + the auto-registered oat-processing) — hide those at
    # cutover once this is validated live on Lucy 2. Uses NORMAL calstat pills
    # (its wrapper publishes real success/failed to the Hub), so no forced pill.
    {
        "id": "applicant-push",
        # ~10 min, not 5, since 2026-08-26: the one q5min job now alternates
        # Carlos's office and Atef's, one office per pass.
        "name": "Applicant Push — Carlos (Q 10 Min)",  # office 11580; named for
        # the same reason Atef's card is — two identical flows on the same
        # machine and schedule, and an unnamed one reads as "the" push
        # rather than one of two (Megan 2026-08-30). Card ID is unchanged:
        # it keys the Ops pill CSS and the Hub Activity rows.
        "creator": "Carlos",
        "emoji": "📲",
        "color": "#F59E0B",
        "category": "📲 Ops",
        "description": "Carlos's ApplicantStream office (11580) applicant push, all in one (Resume Pushing + OAT merged): every ~10 minutes it works the leftover applicant queue — sends the ones with a phone to the AI call list, removes duplicates, re-texts quiet applicants — and at noon & 4 PM posts a Slack to-do of who still needs a number pulled from Indeed.",
        "breakdown": (
            "WHAT IT DOES\n"
            "One warm browser session for **Carlos's office (11580)** works the "
            "**One-App-at-a-time** leftover queue on every pass:\n"
            "**•** Fresh applicants **with a phone** → **sent to the AI call "
            "list**.\n"
            "**•** Duplicates / past-interviews / already-sent → **removed**.\n"
            "**•** Quiet applicants (>1 week) whose text thread is still visible → "
            "**re-texted** the FOR LUCY message, then removed.\n"
            "**•** **No number on file** → it opens their resume to read one; if "
            "it can't (Indeed blocks it), they're **flagged for a human to pull "
            "the number from Indeed by hand** — each resume is read once, never "
            "reopened.\n"
            "**•** Quiet applicants whose thread is **too old to see** → flagged "
            "for a **manual text**.\n\n"
            "TWICE-A-DAY SLACK POST\n"
            "At **noon and 4 PM** it posts to **#alphaletegp-recruiting** (one "
            "thread per day) the to-do list of who still needs a hand — **who "
            "needs a number pulled from Indeed** and **who needs a manual text** "
            "— **grouped by account**, with **how many days** each has been "
            "sitting (🚨 at 2+ days).\n\n"
            "WHEN IT RUNS\n"
            "**Every ~10 minutes, 7 AM–10 PM Central, every day**, on "
            "**Lucy 2**. The job wakes every 5 minutes and works **one office "
            "per pass** — Carlos, then Atef (office 23467, added 2026-08-26), "
            "then Carlos — so each office gets its own clean browser session "
            "and neither can stall the other.\n\n"
            "HOW IT RUNS\n"
            "Drives a **real Google Chrome** on a copy of **Lucy 2's** everyday "
            "browser profile. It signs in with the **shared 'Raf – Captain' "
            "ApplicantStream login** (the same master session the rest of the "
            "fleet uses — *not* a personal login of Carlos's) and then **switches "
            "into office 11580**, so everything it does happens inside Carlos's "
            "office and only there. A session-holder keeps that login warm.\n"
            "Sends, removes and re-texts are **irreversible**. The batch "
            "resume-extract half is **on hold** — Indeed blocks the automated "
            "resume pulls, so those numbers go on the twice-daily to-do list for "
            "a human instead.\n"
            "When a resume **can't be opened** (Cloudflare, or Indeed's sign-in "
            "wall) that's now told apart from a resume that genuinely has no "
            "number: the blocked ones get **retried up to 3 times a day, 45 "
            "minutes apart**, and only then go on the manual list."
        ),
        # No Google Sheet — ApplicantStream action bot only.
        "assignees": ["Lucy 2"],
        # Needs Lucy 2's warm AppStream session (the shared 'Raf – Captain' login,
        # switched into office 11580 — NOT a personal Carlos login; his CarlosNLR
        # account was retired 2026-08-21). A Hub "play" from any machine routes to
        # Lucy 2 via mini-control (run_rerun_id = schedule id).
        "run_machine": "Lucy 2",
        "run_rerun_id": "applicant_push",
        "hide_schedule": True,
        "self_scheduled": True,
        "schedule": {
            # Runs EVERY day across a window. 'daily' shows all 7 days on the This
            # Week strip; time = window start (sorts the card at 7am); time_label =
            # what the tile shows (it runs q5min across the window, not once).
            "frequency": "daily",
            "time": "7:00 AM",
            "time_label": "7am–10pm CST",
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Applicant Push complete — the leftovers queue was worked (sent to the AI call list, removed, re-texted).",
            "message_failed": "❌ Run failed. Check the log above (usually an expired AppStream session or Cloudflare on office 11580), then run again.",
        },
        "actions": [
            {
                "label": "Run",
                "icon": "▶",
                # This button passes NO args, and applicant_push.run defaults to
                # dry-run — so it's a safe PREVIEW, not a live pass. The live pass is
                # the q5min agent (its wrapper injects --live --oat-only). Said plainly
                # here because the help used to promise real sends and deliver none.
                "primary": True,
                "help": "Preview pass — walks Carlos's queue and prints what it WOULD do. Nothing is sent, removed or re-texted; the live pass is the every-5-minutes agent.",
                "module": "automations.applicant_push.run",
                "args_fn": lambda: [],
            },
        ],
    },
    # ── Applicant Push — Atef's office (23467) ────────────────────────────
    # The SAME module and flow as the card above, pointed at a second office
    # (--office 23467). Carlos asked 2026-08-26 for Atef's resumes to be pushed
    # on the same schedule as his. There is NO second LaunchAgent: the one q5min
    # job alternates offices tick by tick, so each office gets a pass every
    # ~10 min. Separate card so a wedge on one office never shows the other green.
    {
        "id": "applicant-push-atef",
        "name": "Applicant Push — Atef (Q 10 Min)",
        "creator": "Carlos",
        "emoji": "📲",
        "color": "#F59E0B",
        "category": "📲 Ops",
        "description": "Atef's ApplicantStream office (23467, Domin8 Acquisitions) applicant push — the same flow as Carlos's, on the same schedule: it works the leftover applicant queue, sends the ones with a phone to the AI call list, removes duplicates, re-texts quiet applicants, and at noon & 4 PM posts a Slack to-do of who still needs a number pulled from Indeed.",
        "breakdown": (
            "WHAT IT DOES\n"
            "One warm browser session for **Atef's office (23467 — Domin8 "
            "Acquisitions)** works the **One-App-at-a-time** leftover queue on "
            "every pass:\n"
            "**•** Fresh applicants **with a phone** → **sent to the AI call "
            "list**.\n"
            "**•** Duplicates / past-interviews / already-sent → **removed**.\n"
            "**•** Quiet applicants (>1 week) whose text thread is still visible → "
            "**re-texted** the FOR LUCY message, then removed.\n"
            "**•** **No number on file** → it opens their resume to read one; if "
            "it can't (Indeed blocks it), they're **flagged for a human to pull "
            "the number from Indeed by hand** — each resume is read once, never "
            "reopened.\n"
            "**•** Quiet applicants whose thread is **too old to see** → flagged "
            "for a **manual text**.\n\n"
            "TWICE-A-DAY SLACK POST\n"
            "At **noon and 4 PM** it posts to **Atef's own recruiting channel** "
            "(#23467-domin8-acquisitions-inc-atef-choudhury, one thread per day) "
            "the to-do list of who still needs a hand — **who needs a number "
            "pulled from Indeed** and **who needs a manual text** — **grouped by "
            "account**, with **how many days** each has been sitting (🚨 at 2+ "
            "days). Atef's names never go to Carlos's channel.\n\n"
            "WHEN IT RUNS\n"
            "**Every ~10 minutes, 7 AM–10 PM Central, every day**, on **Lucy 2** "
            "— the same every-5-minutes job that runs Carlos's office, taking "
            "**one office per pass** (Carlos, then Atef, then Carlos…). Carlos's "
            "office is unaffected: it keeps its own browser profile, its own "
            "files and its own card.\n\n"
            "HOW IT RUNS\n"
            "Drives a **real Google Chrome** on a copy of **Lucy 2's** everyday "
            "browser profile. It signs in with the **shared 'Raf – Captain' "
            "ApplicantStream login** (the same master session the rest of the "
            "fleet uses — **no new login was needed for Atef**) and then "
            "**switches into office 23467**, so everything it does happens inside "
            "Atef's office and only there.\n"
            "Sends, removes and re-texts are **irreversible**. The batch "
            "resume-extract half is **on hold** — Indeed blocks the automated "
            "resume pulls, so those numbers go on the twice-daily to-do list for "
            "a human instead."
        ),
        # No Google Sheet — ApplicantStream action bot only.
        "assignees": ["Lucy 2"],
        "run_machine": "Lucy 2",
        "run_rerun_id": "applicant_push_atef",
        "hide_schedule": True,
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            "time": "7:00 AM",
            "time_label": "7am–10pm CST",
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Applicant Push (Atef) complete — the leftovers queue was worked (sent to the AI call list, removed, re-texted).",
            "message_failed": "❌ Run failed. Check the log above (usually an expired AppStream session or Cloudflare on office 23467), then run again.",
        },
        "actions": [
            {
                "label": "Run",
                "icon": "▶",
                # Same as Carlos's card: NO args beyond the office, and
                # applicant_push.run defaults to dry-run — a safe PREVIEW, not a
                # live pass. The live pass is the every-5-minutes agent.
                "primary": True,
                "help": "Preview pass — walks Atef's queue and prints what it WOULD do. Nothing is sent, removed or re-texted; the live pass is the scheduled agent.",
                "module": "automations.applicant_push.run",
                "args_fn": lambda: ["--office", "23467"],
            },
        ],
    },
    # ── ApplicantStream → Applicant Tracker (Francia; consolidated) ───────
    # ONE module (automations.applicant_tracker.run) drives all four of
    # Francia's ApplicantStream reports as two phases that share ONE login:
    #   morning (reads yesterday) = Call List + 2R Status   → own ~6:45am timer
    #   evening (reads today)     = 2R Retention + First-Day → 8pm launchd
    # Pill: orange after the morning pass, green after the evening pass
    # (daily_runs: 2). First-Day (col R) stays DRY until verified (FIRST_DAY_LIVE).
    {
        "id": "applicant-tracker-sync",
        "name": "Applicant Tracker Sync",
        "creator": "Francia",
        "emoji": "📇",
        "color": "#0EA5E9",
        "category": "🎯 Recruiting",
        "description": "One login syncs all of ApplicantStream into the Applicant Tracker — morning appends the Call List + updates 2R status (reads yesterday), evening appends 2R Retention + marks first-day show-up (reads today), across 17 offices.",
        "breakdown": (
            "WHAT IT DOES\n"
            "🌅 **MORNING** — reads **yesterday**, runs in the **4am flow** "
            "(right after Daily Recruiting Focus):\n"
            "**•** **Export Call List** → Call List tab (owner **A**, data "
            "**B–H**). Appends; no de-dupe.\n"
            "**•** **Update 2R Status** → 2R tab, on rows already there: Offered "
            "**H**, Follow-up **I** (no-show / BOB), BOB date **J**.\n\n"
            "🌙 **EVENING** — reads **today**, runs **~8pm**:\n"
            "**•** **Export 2R Retention** → 2R tab (owner **AT**, 9 cols "
            "**AU–BC**). Appends; no de-dupe.\n"
            "**•** **Confirm First-Day** → 2R **col R** = Y/N. ⚠️ **Dry until "
            "verified** on a real first-day-of-training day.\n\n"
            "HOW IT RUNS\n"
            "On **Lucy 1** as **Lucy Reports**. Any office that doesn't sync (error "
            "or no access) is posted to **#claudecorrections-and-requests**."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1nOuJ5kGtEf25XIgKE-_iu8-tUHA8kZ6hyDaJnaJNmVo/edit"
                      "?gid=792099299#gid=792099299"),
        "assignees": ["Lucy 1"],
        "run_machine": "Lucy 1",
        "run_rerun_id": "applicant_sync",
        "self_scheduled": True,
        "daily_runs": 2,
        # The 2 runs are the morning and evening PHASES, not two passes of the
        # same job, so count them by name: re-running the morning must not tick
        # the evening's box. Without this the card went green at 10:55am on
        # 2026-08-18 off two morning re-runs (Megan). See _week_run_phases.
        "phase_runs": True,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [0, 1, 2, 3, 4, 5],
            # Morning phase moved into the 4am orchestrator flow (after
            # daily_focus) 2026-07-28; evening stays its own 8pm launchd.
            "time": "4:00 AM",
            "time_label": "4 AM flow + 8 PM CST · Mon–Sat",
            "estimated_minutes": 12,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Applicant Tracker synced.",
            "message_failed": "❌ Run failed — check the log (usually an expired ApplicantStream session on Lucy 1), then run again.",
        },
        "actions": [
            {
                "label": "Run morning phase",
                "icon": "🌅",
                "primary": True,
                "help": "Live: appends the Call List + updates 2R status for YESTERDAY (all 17 offices). Re-run if the 4am pass missed it.",
                "module": "automations.applicant_tracker.run",
                "args_fn": lambda: ["morning"],
            },
            {
                "label": "Run evening phase",
                "icon": "🌙",
                "help": "Live: appends 2R Retention for TODAY (owner AT, AU–BC). First-Day (col R) is computed but not written until verified.",
                "module": "automations.applicant_tracker.run",
                "args_fn": lambda: ["evening"],
            },
        ],
    },
    {
        "id": "recruiting-chain",
        "name": "Recruiting Chain",
        "creator": "Carlos",
        "emoji": "\U0001F517",
        "color": "#8B5CF6",
        "category": "\U0001F3AF Recruiting",
        "self_scheduled": True,
        "description": "Runs the three AppStream recruiting pulls back-to-back "
                       "instead of on competing timers \u2014 Funnel Board, then "
                       "Indeed Source Report, then Ad Sales Board. One AppStream "
                       "login is live at a time, and each step starts only when "
                       "the one before it has actually finished.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Three reports write the Alphalete Recruiting Dashboard and all "
            "three log into AppStream. On separate timers they overlapped, "
            "fought over the AppStream session, and (with the resume pusher "
            "also logging in) tripped Cloudflare. This runs them in sequence:\n"
            "**\u2022** **1:10 AM \u2014 full chain:** Funnel Board \u2192 Indeed "
            "Source Report \u2192 Ad Sales Board.\n"
            "**\u2022** **1:00 PM \u2014 refresh:** Indeed Source Report \u2192 "
            "Ad Sales Board.\n\n"
            "TWO PHASES, ONE CARD\n"
            "Amber after the 1 AM chain, green once the 1 PM refresh lands. The "
            "two passes log under different names, so re-running the 1 AM chain "
            "counts once and can never tick the afternoon's box.\n\n"
            "EACH STEP STILL OWNS ITS OWN CARD\n"
            "This card says the CHAIN ran. Funnel Board, Source Report - Indeed "
            "and Ad Sales Board each publish their own run and keep their own "
            "history \u2014 open those for a step's detail or to re-run one on "
            "its own.\n\n"
            "IF A STEP FAILS\n"
            "The chain keeps going: skipping the rest would silently cost a "
            "whole day of data on reports that do not depend on each other. The "
            "failed step reds its own card, and the chain finishes red so this "
            "card shows the pass was not clean.\n\n"
            "OVERLAP GUARD\n"
            "A chain that is somehow still running blocks the next one from "
            "starting \u2014 that skip publishes nothing, so a skipped pass "
            "never paints a false green."
        ),
        "assignees": ["Lucy 2"],
        "run_machine": "Lucy 2",
        # PHASE card, same shape as owner-chat-texts / applicant-tracker-sync:
        # the wrapper publishes both passes under THIS card id with different
        # Report Names, and phase_runs counts DISTINCT names so a re-run of the
        # 1 AM chain cannot green the card with the 1 PM refresh still due.
        "daily_runs": 2,
        "phase_runs": True,
        "schedule": {
            "frequency": "daily",
            # 01:00 -> 01:10 (Megan 2026-09-03). Six other Lucy 2 agents fire at
            # :00 of every hour and two of them log into AppStream
            # (applicant-push, resume-pushing) \u2014 the exact contention this chain
            # exists to end. The card has to carry the agent's real time or
            # "Needs attention" measures lateness against a clock nothing runs on.
            "time": "1:10 AM",
            "time_label": "1:10 AM full chain \u00b7 1:00 PM refresh",
            # 20 was optimistic: on 2026-09-03 the 1 PM chain alone (2 of the 3
            # steps) took 36 min \u2014 indeed 11, ad sales 25. The full chain adds
            # funnel_board (~3). This feeds the lateness grace, so an estimate
            # under the real runtime flags a healthy run as overdue.
            "estimated_minutes": 45,
        },
        "checklist": [],
        "post_run": {
            "message_success": "\u2705 Recruiting chain finished clean.",
            "message_failed": "\u274c A step in the chain failed \u2014 open that "
                              "step's own card for its log, fix, then re-run "
                              "the step or the chain.",
        },
    },
    {
        "id": "social-media-posting",
        # Non-breaking spaces keep "(12 + 4 CST Daily)" together so the cadence
        # wraps as one clean unit onto line 2 of the strip pill (same trick as
        # rc-autoread's "(Q 10 Min)" and the Brand Health card).
        "name": "Alphalete social media posting",
        "creator": "Megan",
        "emoji": "📣",
        "color": "#EC4899",
        "category": "📸 Social",
        "description": "Turns photos reps drop in #alphaletesocialmedia into brand-safe, captioned social posts — screens the photo, auto-edits it, drafts a caption, collects ✅/❌ approvals, then schedules the approved post.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Watches **#alphaletesocialmedia**. When a rep drops a photo, Lucy:\n"
            "**•** **Brand-safety screens** it (flags alcohol / profanity / "
            "anything unprofessional).\n"
            "**•** **Auto-edits** it (enhance + crop) and **drafts a caption** "
            "in our voice.\n"
            "**•** Collects the approvers' ✅ / ❌ on the photo + caption, then "
            "once both pass, **schedules the post** (Zoho).\n\n"
            "WHEN IT RUNS\n"
            "**Noon and 4 PM CST** on the mini. **Run Now** triggers an extra "
            "pass.\n\n"
            "GOOD TO KNOW\n"
            "**•** One approval round-trip per run (propose → react → next run "
            "collects & schedules), so the two daily passes move a photo ~twice "
            "as fast. **Run Now** pushes it through once people have reacted.\n"
            "**•** Each photo is tracked by its Slack timestamp and handled "
            "once — a lock stops runs from colliding on the same photo."
        ),
        # No Google Sheet — Slack + Anthropic + Zoho APIs only.
        "assignees": ["Lucy 1"],
        # Runs on its own launchd timer (noon + 4 PM) — hide the DUE-TODAY +
        # schedule pills on the report page (cadence is in the breakdown).
        "hide_schedule": True,
        # Self-running background job: never reports a per-day completion to the
        # Hub, so keep it out of the "due today / not completed" tallies.
        "self_scheduled": True,
        # Fires 2× a day (12 PM + 4 PM). The tile stays amber showing "N/2"
        # until the 4 PM pass lands, then turns green — instead of reading
        # done at noon with the 4 PM post still due.
        "daily_runs": 2,
        "schedule": {
            "frequency": "daily",
            # Runs TWICE (12 + 4). time_label carries both on the tile; `time`
            # stays the sortable 12:00 start so it still orders at noon.
            "time": "12:00 PM",
            "time_label": "12 PM + 4 PM CST",
            "estimated_minutes": 3,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Scan complete — new photos screened + proposed, ready approvals scheduled. (Approvals advance one round-trip per run; use Run Now to advance faster.)",
            "message_failed": "❌ Run failed. Check the log above (usually a Slack or Anthropic API / rate-limit issue), then run again.",
        },
        "actions": [
            {
                "label": "Run Now",
                "icon": "▶",
                "primary": True,
                "help": "Do an extra pass now — screen + propose new photos and schedule any that are fully approved.",
                "module": "automations.brand_audit.social_inbox",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "lucyeco-social",
        "name": "LucyECO Social",
        "creator": "Megan",
        "emoji": "📸",
        "color": "#8B5CF6",
        "category": "📸 Social",
        "description": "ICD offices' own socials + Google reviews, one Slack room each: announces new sign-ups, makes the office's room, posts approved photos from the office's own Zoho, replies to their Google reviews, and DMs the owner if a page disconnects.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Every 10 minutes (7 AM–9 PM CST) on Lucy 3:\n"
            "**•** **New sign-ups** from lucyeco…/join-lucyeco-social are "
            "announced in **#alphaletemarketingbrandhealth**.\n"
            "**•** An office that asked for a Slack room gets a private "
            "**#<company-name>-lucyeco-social** with Megan, Eve, the ICD, Lucy "
            "and @hubposter in it.\n"
            "**•** For every **live** office: photos dropped in its room are "
            "screened, edited and captioned for ✅/❌; approved ones post from "
            "the office's **own Zoho** on its own computer (one a day, 8 AM–6 "
            "PM office time); Google reviews get replies (4–5★ automatic, "
            "lower ones wait for ✅); the owner is DMed if one of their chosen "
            "pages disconnects.\n\n"
            "GOOD TO KNOW\n"
            "**•** New offices start **dry**: nothing posts until their row "
            "says live. Setup: resources/online-presence-install.md.\n"
            "**•** **Indeed is never replied to**, only flagged.\n"
            "**•** The pill reports a clean pass once an hour and any failure "
            "right away."
        ),
        "assignees": ["Lucy 3"],
        "run_machine": "Lucy 3",
        "hide_schedule": True,
        "self_scheduled": True,
        "schedule": {
            "frequency": "daily",
            "time": "7:00 AM",
            "time_label": "Every 10 min · 7 AM–9 PM CST",
            "estimated_minutes": 2,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Pass complete — sign-ups announced, rooms made, live offices' photos and reviews handled.",
            "message_failed": "❌ A pass failed. Open the log (output/logs/lucyeco-social-rooms-<date>.log on Lucy 3), fix, and it runs again in 10 minutes.",
        },
        "actions": [
            {
                "label": "Run Now",
                "icon": "▶",
                "primary": True,
                "help": "An extra pass now: announce sign-ups, make rooms, and handle live offices.",
                "module": "automations.online_presence.run",
                "args_fn": lambda: ["--live"],
            },
        ],
    },
    {
        "id": "lucyeco-social-weekly",
        "name": "LucyECO Social weekly card",
        "creator": "Megan",
        "emoji": "🩺",
        "color": "#8B5CF6",
        "category": "📸 Social",
        "description": "Fridays at noon: each live office's LucyECO Social scorecard in its own Slack channel (Alphalete's in #alphaletesocialmedia), with the score, how to raise it, and quick actions.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Fridays at **noon CST** on Lucy 3, for **Alphalete** and every "
            "**live** office:\n"
            "**•** **Score out of 100** (4 parts of 25) with the change from last "
            "week and a line graph.\n"
            "**•** **Reviews**: Google, Indeed and Glassdoor ratings, each linked "
            "to its reviews page; anything under 4.5★ is red.\n"
            "**•** **Posts** this week (goal 2–3), **When people Google you** (how "
            "many of the top 5 are theirs, goal all 5), and **Your info online** "
            "(the brand audit checklist: Google listing, website, social links, "
            "website wording).\n"
            "**•** Each part says **how to raise the score**, then **Rank Higher "
            "On Google** ideas and **⚡ Quick actions you can take this week** "
            "(review link, 📸 New post, Google description rewrite).\n"
            "**•** Posts the picture in the office's **Slack channel**, with the "
            "links, new reviews and the full PDF in its thread.\n\n"
            "GOOD TO KNOW\n"
            "**•** Indeed and Glassdoor ratings come from the Google search: both "
            "sites block Lucy, and she doesn't get around that.\n"
            "**•** Bad reviews don't wait for Friday: they alert within ~10 "
            "minutes (the LucyECO Social card)."
        ),
        "assignees": ["Lucy 3"],
        "run_machine": "Lucy 3",
        "hide_schedule": True,
        "self_scheduled": True,
        "schedule": {
            "frequency": "weekly",
            "time": "12:00 PM",
            "time_label": "Fridays 12 PM CST",
            "estimated_minutes": 5,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Weekly cards posted in every live office's room.",
            "message_failed": "❌ A card failed. Open the log (output/logs/lucyeco-social-weekly-<date>.log on Lucy 3); the other offices still got theirs.",
        },
        "actions": [
            {
                "label": "Run Now",
                "icon": "▶",
                "primary": True,
                "help": "Build and post every live office's card now.",
                "module": "automations.online_presence.weekly_card",
                "args_fn": lambda: ["--live"],
            },
        ],
    },
    {
        "id": "lucyeco-launch-studio",
        "name": "LucyECO Launch Studio",
        "creator": "Megan",
        "emoji": "🚀",
        "color": "#8B5CF6",
        "category": "📸 Social",
        "description": "Launch a new office live on the install call: logo, social branding, recruiting website, domain, company email and listings, in one page.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Run it on the call with the owner, top to bottom:\n"
            "**•** **Company** + basics (Alphalete org = shield logos).\n"
            "**•** **Logo**: upload theirs (Lucy grades it: good / web only / redo) or make 6 options, "
            "with a box for their ideas (\"red fire and a wolf\"). Every format: no background, white, "
            "JPEG, print PDF, icon.\n"
            "**•** **Social branding**: profile picture + Facebook, LinkedIn, X and YouTube covers.\n"
            "**•** **Story, links, 10–15 photos** → **preview the site** (10 locked layouts, words editable).\n"
            "**•** **Go live** on their domain (bought in the Alphalete Cloudflare account first), "
            "then **company email** settings and the **Google + Bing listing** steps.\n\n"
            "HOW TO OPEN IT\n"
            "On Megan's Mac: `streamlit run automations/online_presence/launch_app.py` "
            "(or the **launch-studio** preview). It needs the Cloudflare key, so it isn't a public page.\n\n"
            "GOOD TO KNOW\n"
            "**•** Nothing is bought and no accounts are made here: buying the domain and making the "
            "Workspace inbox stay with a person.\n"
            "**•** Every step can be redone."
        ),
        "assignees": ["Megan"],
        "self_scheduled": True,
        "hide_schedule": True,
        "schedule": {"frequency": "on_demand", "estimated_minutes": 45},
        "checklist": [],
    },
    {
        "id": "vantura-payroll",
        "name": "Vantura Weekly Payroll (prep)",
        "creator": "Carlos",
        "emoji": "🧾",
        "color": "#2E86AB",
        "category": "📊 Metrics",
        "description": "Preps the week on the Vantura Master Sales Board so Carlos only enters judgement inputs: downloads the ICD dd Detail crosstab itself from Tableau (Direct Deposit ICD VIEW → DD DETAIL), loads it into RAW with the week stamp, sets Commission!B1, re-points the per-campaign P&L, refreshes, and DMs Carlos as Lucy.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Downloads the **ICD dd Detail** crosstab straight from "
            "Tableau — no manual export needed (real-Chrome CDP pull, same "
            "route as the churn report).\n"
            "**•** Appends the week's rows to **RAW** (cols A–H; the "
            "Commission ARRAYFORMULA in col I computes itself) and stamps "
            "the week number in col A.\n"
            "**•** Sets **Commission!B1** to the new week.\n"
            "**•** Re-points the per-campaign **P&L** formulas, triggers "
            "**Refresh commission sheets**, and runs the read-only checks.\n"
            "**•** DMs **Carlos** as Lucy: week loaded, RAW row range, sync "
            "summary, what's left to do by hand.\n\n"
            "WHAT STAYS HUMAN\n"
            "Bonuses / no-pay / rate changes, final verify, and printing the "
            "commission pack. The week auto-locks Thursday ~11am via the "
            "board's own Apps Script trigger.\n\n"
            "WHEN IT RUNS\n"
            "**Wednesdays 11:00 AM** on Lucy 2. Currently DRY-RUN gated: it "
            "pulls and previews everything but writes nothing until the run "
            "is sandbox-verified and the wrapper is flipped to --live."
        ),
        # Deep-links to the RAW tab this run appends the week's rows to
        # (sh.worksheet("RAW") in vantura_payroll/run.py).
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY/edit"
                      "?gid=1425857248#gid=1425857248"),
        "assignees": ["Lucy 2"],
        # Runs on Lucy 2 — its warm Tableau session + the Wednesday 11am launchd
        # job (com.alphalete.vantura-payroll-wed) live there. A Hub "play" from
        # ANY machine routes the run to Lucy 2 via the mini-control queue.
        "run_machine": "Lucy 2",
        "run_rerun_id": "vantura_payroll",
        # Self-running weekly launchd job: it doesn't report a per-day completion
        # to the Hub, so keep it out of the "due today / not completed" tallies.
        "self_scheduled": True,
        "schedule": {
            "frequency": "weekly",
            "weekdays": [2],  # Wednesday
            "time": "11:00 AM",
            "estimated_minutes": 10,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Payroll prep done — crosstab pulled, week loaded into RAW, Commission!B1 set, P&L refreshed. Check the log for the RAW row range and the checks, then enter bonuses/no-pay/rates, verify, and print.",
            "message_failed": "❌ Run failed. Check the log above (usually the Tableau pull or a RAW column-map mismatch), fix, then run again.",
        },
        "actions": [
            {
                "label": "Run Prep",
                "icon": "▶",
                "primary": True,
                "help": "Pulls the DD Detail crosstab from Tableau and preps the week (DRY-RUN while the scaffold is unverified — previews everything, writes nothing).",
                "module": "automations.vantura_payroll.run",
                "args_fn": lambda: [],
            },
        ],
    },
    {
        "id": "vantura-churn",
        "name": "Vantura Churn & Activations (daily board refresh)",
        "creator": "Carlos",
        "emoji": "📉",
        "color": "#2E86AB",
        "category": "📊 Metrics",
        "description": "Refreshes the Vantura Master Sales Board every morning: pulls each owner's 60-day Order Log, the Churn Rates dashboard and the Activation Rates view from Tableau, computes the 0-30 bases/disconnects and the 0-30 / 31-60 activation rates, reconciles both against their dashboards, writes Carlos's LUCY CHURN + Activations tabs and Atef's Churn tab. As of 2026-07-20 it only REFRESHES the board (runs --no-post); the B2B Metrics run (7:45am) takes the churn screenshots from that board and posts them.",
        "breakdown": (
            "WHAT IT DOES\n"
            "**•** Pulls the **Order Log**, the **Churn Rates** crosstab "
            "and the **Activation Rates** view.\n"
            "**•** Computes per-product activation bases + 0-30 disconnects, "
            "and the office **0-30 / 31-60 activation rates**.\n"
            "**•** Builds a **per-rep 0-30 activation-rate list** (ranked, "
            "reps with data only). The 0-30 bucket doesn't exist in Tableau "
            "— it's rebuilt by summing the 0-7 / 8-14 / 15-30 buckets.\n"
            "**•** **Reconciles before writing** — churn base/rate vs CHURN "
            "RATES, and the per-rep rates vs the office totals. Normal "
            "Tableau refresh drift is tolerated (base ±10%, churn ±0.5pp) "
            "and logged; a bigger gap writes NOTHING and emails Megan.\n\n"
            "WHEN IT RUNS\n"
            "**Daily 7:00 AM** on Lucy 2 (refresh only). The B2B Metrics run "
            "posts from it at **7:45 AM**."
        ),
        # Deep-links to the LUCY CHURN tab this run refreshes.
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY/edit"
                      "?gid=1629055677#gid=1629055677"),
        "assignees": ["Lucy 2"],
        # Runs on Lucy 2 — its warm Tableau session + the daily 7am launchd
        # job (com.alphalete.vantura-churn-daily) live there. A Hub "play"
        # from ANY machine routes the run to Lucy 2 via the mini-control queue.
        "run_machine": "Lucy 2",
        "run_rerun_id": "vantura_churn",
        # Self-running daily launchd job: it doesn't report a per-day
        # completion to the Hub, so keep it out of "due today" tallies.
        "self_scheduled": False,
        "schedule": {
            "frequency": "daily",
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 15,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Board refreshed — bases, disconnect rolloff, and activations written; numbers reconciled against the Churn Rates dashboard before any write.",
            "message_failed": "❌ Run failed — the board was NOT written, so it's showing the previous run's numbers (stale, not wrong). Don't just re-run: the reconcile gate already tolerates normal Tableau refresh drift (base ±10%, churn ±0.5pp), so a mismatch means the Order Log and the CHURN RATES dashboard genuinely disagree by more than that. Check the Order Log pull (owner filter / 60-day window), then whether CHURNRATES has finished refreshing, before re-running or touching the sheet by hand. A failure is flagged in #claudecorrections-and-requests.",
        },
        "actions": [
            {
                "label": "Refresh Now",
                "icon": "▶",
                "primary": True,
                "help": "Full refresh: pull, compute, reconcile, write. The reconcile gate means a bad pull can never write the board.",
                "module": "automations.vantura_churn.run",
                "args_fn": lambda: [],
            },
            # No secondary actions on purpose — the "⚙️ More actions" expander
            # only renders when one exists, so the card stays a single button
            # (Megan 2026-07-18). Dry runs are still available via
            # `lucy rerun vantura_churn --dry-run`.
        ],
    },
    {
        "id": "att-churn",
        "name": "B2B Churn — Wireless / New INT / AIR tabs (all offices)",
        "creator": "Carlos",
        "emoji": "📉",
        "color": "#8E44AD",
        "category": "📊 Metrics",
        "description": "Fills the 'Lucy Wireless Churn', 'Lucy New INT Churn' and 'Lucy AIR Churn' tabs on EVERY B2B office's board — the persistent, dated, per-rep churn report Carlos wanted these three products to have (built 2026-07-19 to 'act like the D2D fiber-office metrics report'). Currently Carlos (Vantura Master Sales Board) + Atef/Domin8 (All In One - Atef); adding an office is one config row, no new Tableau view. Crosstab-pulls three ALL-TEAM CHURNRATES views (CarlosTEAMWireless / CarlosTEAMNewINTEXP / CarlosTEAMAIREXP) ONCE each, then slices every office's owner out in code and runs the D2D new_internet_churn fill (dated column, missing reps, colours, dark-rep hide). Posts nothing — the B2B Metrics run (7:45am) posts its own churn SCREENSHOTS separately; these are the maintained sheet tabs.",
        "breakdown": (
            "WHAT IT DOES\n"
            "Fills the **Lucy Wireless / New INT / AIR churn** tabs on every "
            "B2B office's board — a dated per-rep churn column each morning "
            "(ranked, coloured, missing reps added). It pulls the three "
            "all-team churn views once and slices each office out in code, so "
            "adding an office is one config row. Writes the tabs only — **posts "
            "nothing** (the B2B Metrics run posts the churn screenshots).\n\n"
            "OFFICES\n"
            "Carlos (Vantura Master Sales Board) + Atef/Domin8 (All In One - "
            "Atef).\n\n"
            "WHEN IT RUNS\n"
            "In the **4am flow** on Lucy 2, right after Vantura Churn (they "
            "share one Chrome session, so it runs after Vantura finishes). A "
            "failed pull keeps the previous numbers and is flagged in "
            "**#claudecorrections-and-requests**."
        ),
        # Deep-links to the Lucy Wireless Churn tab (New INT gid 916425770,
        # AIR gid 866551208 are the sibling tabs in the same workbook).
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY/edit"
                      "?gid=2062141872#gid=2062141872"),
        "assignees": ["Lucy 2"],
        # Runs on Lucy 2 — Carlos's Tableau identity owns these custom views,
        # and the daily 7:15am launchd job (com.alphalete.att-churn-daily) lives
        # there. A Hub "play" from ANY machine routes to Lucy 2 via mini-control.
        "run_machine": "Lucy 2",
        "run_rerun_id": "att_churn",
        # Runs in Lucy 2's 4am orchestrator flow, sequenced `after` vantura_churn
        # (they share the CDP Chrome; the port-9246 lock serializes them). Moved
        # off the standalone 7:15am launchd 2026-07-28.
        "schedule": {
            "frequency": "daily",
            "time": "4 AM flow (when data's ready)",
            "estimated_minutes": 12,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Tabs filled — Wireless, New INT and AIR churn each got today's dated column (per-rep, ranked, coloured).",
            "message_failed": "❌ Run failed — one or more of the three churn tabs did NOT update, so they're showing the previous run's numbers (stale). Usual cause on Lucy 2: the CDP Chrome/Tableau session (TargetClosedError = a human's Chrome or a crash mid-pull), or a CHURNRATES view that hasn't refreshed. A failure is flagged in #claudecorrections-and-requests.",
        },
        "actions": [
            {
                "label": "Fill Now",
                "icon": "▶",
                "primary": True,
                "help": "Pull all three products and write the tabs. Preview (no write) via `lucy --machine \"Lucy 2\" rerun att_churn` (drop --fill).",
                "module": "automations.att_order_log.churn_run",
                "args_fn": lambda: ["--fill"],
            },
        ],
    },
    {
        "id": "ao-cleanup",
        "name": "AO Slack Channel Cleanup",
        "creator": "Eve",
        "emoji": "🧹",
        "color": "#8B5CF6",
        "category": "📲 Ops",
        "description": "Once a month, lists everyone who is actually in the Slack "
                       "channels Rafael is cleaning up — one row per person per "
                       "channel — and flags who shouldn't be there: people already "
                       "terminated, second accounts under the same name, outsiders "
                       "from another workspace, and invitees who never posted a "
                       "single message.",
        "breakdown": (
            "WHY IT MATTERS\n"
            "People get invited to a channel and never start selling, come back "
            "under a second account with a different email, or get let go and "
            "sit in the channel for a year. Nobody was tracking any of it and "
            "there was no list to work from — just the channels themselves.\n\n"
            "WHAT IT DOES\n"
            "Asks Slack for the REAL member list of every channel on the "
            "**Channel** dropdown (`conversations.members`), resolves each name "
            "and email, and writes one row per person per channel. Then it fills "
            "**Notes** with what Rafael needs in order to decide:\n"
            "• **Terminated MM/DD/YYYY** — cross-referenced against the "
            "'Terminated Reps' tab in the same workbook\n"
            "• **N Slack accounts under this name** — the second-account case\n"
            "• **EXTERNAL** — belongs to another workspace (Slack Connect), so "
            "only the channel applies, never 'Remove from AO'\n"
            "• **Never posted here** — invited, never spoke\n"
            "• the date they joined the channel, where Slack recorded it\n\n"
            "Rafael ticks **Remove from channel** / **Remove from AO**. Those "
            "ticks are CARRIED FORWARD on every rerun, matched by Slack ID — so "
            "a rename, or two people sharing a name, can't move them.\n\n"
            "WHAT IT NEVER TOUCHES\n"
            "The tab's layout is Eve's. Columns are found by their header label "
            "and written one range each; the header row, the banding, the column "
            "widths and the colours on the Channel dropdown are never written. "
            "Re-writing that dropdown is exactly what wiped its colours on "
            "2026-09-10 — the Sheets API does not hand those colours back, so "
            "they cannot be restored in code.\n\n"
            "WHEN IT RUNS\n"
            "**1st of each month, no fixed time** — P3, so it lands wherever the "
            "queue has room.\n\n"
            "NEEDS\n"
            "The read-only Slack token at "
            "`~/.config/recruiting-report/slack-read-token` (app 'AO Cleanup': "
            "channels:read, groups:read, users:read, users:read.email). It is "
            "separate from the token the reports post with, so revoking one "
            "cannot take the other down."
        ),
        "sheet_url": ("https://docs.google.com/spreadsheets/d/"
                      "1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4/edit"
                      "#gid=329631916"),
        "assignees": ["Lucy 1"],
        "schedule": {
            "frequency": "monthly",
            "day_of_month": 1,
            "estimated_minutes": 12,
        },
        "checklist": [],
        "post_run": {
            "message_success": "✅ Tab refreshed — Rafael can go tick boxes. The "
                               "ticks he had already made were kept.",
            "message_failed": "❌ Run failed. If the log says NoReadToken, this "
                              "machine is missing "
                              "~/.config/recruiting-report/slack-read-token.",
        },
        "actions": [
            {
                "label": "Refresh Now",
                "icon": "▶",
                "primary": True,
                "help": "Re-read every channel and rewrite the tab. Rafael's "
                        "ticks are preserved and no formatting is touched.",
                "module": "automations.ao_cleanup.run",
                "args_fn": lambda: [],
            },
            {
                "label": "Quick refresh (no history)",
                "icon": "⚡",
                "primary": False,
                "help": "Same thing in about a minute. It skips the channel "
                        "history replay, so 'Never posted here' and the join "
                        "dates keep the previous run's values.",
                "module": "automations.ao_cleanup.run",
                "args_fn": lambda: ["--skip-history"],
            },
        ],
    },
]
