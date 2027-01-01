"""Publish a completed orchestrator run to the Hub's shared "Hub Activity" tab.

The Hub marks a card "ran today" by reading SUCCESS rows from this tab
(dashboard._hub_recent_runs → _was_run_successfully_today). Runs the mini does
on its own never reached the Hub because they only updated the orchestrator's
local day_state — a different machine, a different store (Megan 2026-06-25:
"if reports were ran, even by the mini, they should be marked as ran on the
Hub"). So when a report finishes DONE, we append the same shape of row the Hub
writes for a click-run.

This is WRITE-ONLY and one-sided: the Hub already reads the tab, no Hub change
needed. Best-effort — never raises into the orchestrator loop.

NOTE: the Hub keys on its CARD id, which differs from our schedule_config
report_id (underscores vs hyphens, sometimes a different name). _HUB_CARD maps
ours → theirs. A report with no Hub card (weather_alert) is a no-op.
"""
from __future__ import annotations

import datetime as dt
import re
import socket
import uuid
from pathlib import Path

from automations.recruiting_report import fill as _fill
from automations.shared import hub_log
from automations.shared.hub_identity import activity_machine as _activity_machine

# The Hub Activity tab lives on the intake/backlog workbook (matches
# dashboard.HUB_ACTIVITY_SHEET_ID / HUB_ACTIVITY_TAB).
HUB_ACTIVITY_SHEET_ID = hub_log.SHEET_ID
HUB_ACTIVITY_TAB = hub_log.TAB
# Column order must match dashboard.HUB_ACTIVITY_HEADERS exactly.
#   RunID, Started At, Report ID, Report Name, User, Machine, PID, Status, Ended At

# orchestrator report_id -> Hub CARD id. Reports absent here have no Hub card.
_HUB_CARD = {
    # Published from lucy_transcriber/run.py itself, only when a transcript
    # was delivered (its 2-min wrapper ticks mostly find nothing).
    "lucy_transcriber": "lucy-transcriber",
    # ONE CARD, MANY CLOCKS. The same-day timer is the SAME report on a second
    # clock -- hourly 09:10-19:10 on Lucy 3 -- so its fires belong on the Apex
    # card, not on a second one the resolver would invent from an unmapped id.
    # Without this line the 12/28 fires published nothing at all (2026-12-29).
    "apex_same_day": "apex-new-starts",
    # Nico's Verizon daily metrics -> the shared office-metrics card (Megan
    # 2026-11-07: he is "added to the metrics one", no card of his own).
    "verizon_daily_nicolas": "office-metrics",
    # His live-apps tally belongs to the ECO relay card with his knocks.
    "verizon_slack_tally": "icd-alerts-poster",
    "rep_knock_threads": "rep-knock-threads",
    "rep_knock_threads_dry": "rep-knock-threads",
    "promo_watch": "promo-watch",
    "promo_watch_dry": "promo-watch",
    "focus_first_to_second": "focus-first-to-second",
    "att_focus_raf": "recruiting",
    "carlos_focus": "recruiting-carlos",
    "alphalete_org_focus": "recruiting-alphalete-org",
    "daily_focus": "daily-focus",
    "daily_rep_breakdown": "daily-rep-breakdown",
    # Without this the report self-registers a "🗂 Auto-registered" library
    # card keyed on its report_id, its pill greens THERE, and the hand-built
    # card stays white forever. [[reference_hub_card_rendering_rules]]
    "rc_contact_sync": "rc-contact-sync",
    # Same trap, underscore vs hyphen: run.py publishes 'birthday_reminders',
    # the hand-built card is 'birthday-reminders'. Without this line the pill
    # greens on an auto-registered dupe and the real card sits white.
    "birthday_reminders": "birthday-reminders",
    # Raf's 6am mind map — its own LaunchAgent, so the wrapper publishes and
    # this line is what keeps the pill on the hand-built card.
    "sales_board_mind_map": "sales-board-mind-map",
    # Raf's local office — folded onto the shared card with the other offices
    # (Megan 2026-07-16); it just still runs its own older module.
    "daily_metrics": "office-metrics",
    # Sunday Weekly Knock Dispositions board — NO card of its own (Megan
    # 2026-08-22): it posts into the same per-office Metrics threads, so its
    # runs land on the same shared card.
    "weekly_knock_dispositions": "office-metrics",
    # The Sun+Mon PDF of the SAME boards into the SAME thread (Raf 2026-09-07)
    # — same reasoning, same card, and naming it here is what stops the
    # orchestrator pill from auto-creating a second one.
    "weekly_dispo_pdf_slack": "office-metrics",
    "fiber_activations": "fiber-activations",
    "captainship_activations": "captainship-activations",
    "captainship_churn": "captainship-new-internet-wireless-churn",
    "captainship_cancel_rate": "captainship-cancel-rate",
    "captainship_raf_metrics": "captainship-raf-metrics",
    "owners_metrics_churn": "owners-metrics-churn",
    "recruiter_retention_daily": "daily-1st-round-recruiter-percent",
    # The audit's registry key was renamed underscore -> hyphen on 2026-09-02 to
    # match the id run.py actually writes. Its card SELF-REGISTERED under the old
    # underscore id, so without this line the rename would resolve to a brand new
    # `vantura-board-audit` card and orphan the one carrying all its history.
    # The card id is not the report id and does not have to follow it.
    "vantura-board-audit": "vantura_board_audit",
    "recruiter_retention_weekly": "ongoing-1st-round-recruiter-retention",
    "country_metrics": "country-metrics",
    "int_wow_penetration": "int-wow-penetration",
    "org_sales_board": "org-sales-board",
    "org_sales_board_email": "sales-board-screenshot-email",
    # LIVE, and its hyphenated card is gone (Megan 2026-08-25). It published to
    # `country-sales-board-email` through 2026-08-02; that card no longer exists
    # in either set, so since then the phantom guard has been auto-creating and
    # using the library card `country_sales_board_email` — which is where every
    # run since (incl. 2026-08-25 09:54 success) actually landed. Name the card it
    # really uses instead of a dead id the guard has to route around.
    "country_sales_board_email": "country_sales_board_email",
    # all_units_board_email: RETIRED 2026-07-31 — the All Units board stopped
    # being its own email and became the second section of the Org Sales Board
    # email (org_sales_board.screenshot_email, ALLUNITS_PREFIX). Its board entry
    # is gone from board_emails.boards, so the command now exits "unknown board
    # all-units". Last run 2026-08-01; its card is gone too. Mapping removed
    # rather than repointed — there is nothing left to publish.
    # The daily 'All Units' board FILL (all_campaigns_board, runs right after the
    # org board every day) was self-wiring to its own auto-registered
    # all_campaigns_board card, leaving the real hand-built "All Units Org Sales
    # Board" card (all-units-board) permanently white even though the fill
    # succeeds daily. Route the fill's pill to the real card (Megan 2026-08-02 —
    # the 7/31 repoint pointed the card at the board but never wired the publish).
    # The dupe all_campaigns_board library card is deleted alongside this.
    "all_campaigns_board": "all-units-board",
    # The daily Slack POST of the board (replaces the VA's manual post) — a
    # separate card from the board FILL above. Publishes only when it actually
    # posts, not on every 25-min pass.
    "org_board_slack": "org-sales-board-slack",
    # Added when this was a standalone launchd job outside the 4am batch, so a
    # blocked run wouldn't look exactly like a clean one — it ran unreported
    # until 2026-07-19, when a reconciliation failure went unnoticed for a day.
    # It joined Lucy 2's 4am flow 2026-07-23 and the 7:00 standalone
    # (com.alphalete.vantura-churn-daily) was retired 2026-08-14; the mapping
    # still matters, it's what puts the FLOW run on the card.
    "vantura_churn": "vantura-churn",
    # Vantura Weekly Payroll PREP (Carlos). Standalone Wed-11am LaunchAgent on
    # Lucy 2 (com.alphalete.vantura-payroll-wed) — LIVE since 2026-07-15 but it
    # never published, so its card was ALWAYS grey and a missed/failed weekly run
    # looked identical to a clean one. Wrapper now calls publish_done; this maps
    # it to the card (2026-07-22).
    "vantura_payroll": "vantura-payroll",
    # B2B Churn (Carlos) → Lucy Wireless / New INT / AIR Churn tabs. Standalone
    # LaunchAgent on Lucy 2 (com.alphalete.att-churn-daily, deploy/att_churn_daily.sh,
    # 7:15am), never in the 4am batch. Was a hand-run report until 2026-07-21, when
    # it went stale because nobody kicked it and it had no schedule. Same lesson as
    # vantura_churn: without this entry its card stays grey and a missed/failed run
    # looks identical to a clean one.
    "att_churn": "att-churn",
    # New-start onboarding: ONE CARD PER JOB, not one per family (Megan
    # 2026-08-25). These were briefly merged onto a single card, which was the
    # wrong read of the office-metrics precedent — that card merges twelve runs
    # of the SAME module on the SAME machine in the SAME batch. These three run
    # on three machines on three cadences, and a card is the Hub's unit of "did
    # THIS run on THIS box at THIS time": one pill cannot show Blue Ink failing
    # while Headshots succeeds, one schedule string cannot be three cadences,
    # and the card lands on all three profiles at once. Split back.
    "bg_check_sync": "bg-check-sync",
    "blueink_docs": "blueink-docs",
    "headshots": "headshot-bot",
    # The Monday thread post (weekly_thread.py) had self-registered a library
    # card of its own, so a manual `_now` run left the real card reading "no run
    # logged" all day. It belongs on the Headshot Bot card — same job, same
    # machine, same weekly cadence.
    "headshots_monday": "headshot-bot",
    # DD / Organization Bulletin: standalone LaunchAgent on the mini
    # (com.alphalete.dd-bulletin-thu, deploy/dd_bulletin_thu.sh, Thursday
    # 10:30-13:00) since 2026-07-30 — never in the 4am batch, so without this
    # entry its card stays grey and a week that never went out looks exactly like
    # a clean one. Its wrapper publishes ONLY on a pass that actually emailed:
    # the other six passes are quiet holds waiting for Eve to fill the tab.
    "dd_bulletin": "dd-bulletin",
    # The HAND-RELEASED send lands on the SAME card (Megan 2026-09-03). Only the
    # gate's own `--check --send` published phase 2; a send let go by hand
    # (`lucy rerun dd_bulletin_send`, send.py direct) published NOTHING, because
    # the id ends in _send and so matched hub_coverage._SKIP_RE — resolve_card
    # returned None and the run went into the void. The card then sat 1/2 =
    # purple "awaiting ✅" on a Thursday the bulletin had genuinely gone out:
    # 8/20 (13:26) and 9/3 (11:34, posted to #alphalete-sales by Lucy). An
    # EXPLICIT mapping here overrides _SKIP_RE — the same fix org_board_slack
    # needed — so the release greens the pill whichever path let it go. It also
    # stops the id self-registering a duplicate library card, which is what put
    # a second DD Bulletin tile on the Hub.
    "dd_bulletin_send": "dd-bulletin",
    # Override Bulletin: standalone LaunchAgents on the mini (Lucy 1) — the Friday
    # FILL (override_bulletin_fri.sh) and SEND (override_bulletin_send_fri.sh),
    # never in the 4am batch. Missing here since it shipped, so a clean fill
    # published NOTHING and the card sat white even on a good run — a silent miss
    # looked identical to a clean one (same bug as vantura_churn / b2b_metrics).
    # The fill wrapper now calls publish_done on a real write; this line routes it
    # to the card. (2026-08-07)
    # Recruiting chain (Lucy 2, standalone agents 01:10 + 13:00). It published
    # through the SLOW path: with no entry here, resolve_card fell past the
    # curated fast path to existing_card_ids(), a LIBRARY SHEET READ over the
    # network, before it could write the row — and publish_done swallows any
    # exception and returns False. On 2026-09-03 the 1 PM chain finished clean
    # (13:00:01 → 13:36:20, both steps exit 0) and the card still read "no run
    # logged", on a machine whose Sheets calls were timing out in bursts that
    # morning (ad_sales_board aborted its preflight four times, 04:23–05:55).
    # An explicit mapping to a HARDCODED card id is the documented local fast
    # path — no network before the write. (Megan 2026-09-03)
    "recruiting_chain": "recruiting-chain",
    "override_bulletin": "override-bulletin",
    "recognition_tab": "recognition-tab",
    "pnl_office": "pnl-office",
    "sales_boards": "sales-boards",
    "vantura_slack_sales": "vantura-slack-sales",
    # Was mapped to "b2b-quality", a card that never existed — its daily pill
    # published into the void (Hub ORPHAN). Now maps to its real auto-registered
    # library card. The phantom-guard in hub_coverage.resolve_card also catches
    # this class of dangling mapping. (2026-07-27)
    "b2b_quality": "b2b_quality",
    # B2B Metrics: standalone LaunchAgent on Lucy 2 (com.alphalete.b2b-metrics,
    # deploy/b2b_metrics.sh, 7:45am) — never in the 4am batch. Missing here since
    # it shipped, so it posted its whole thread every morning while its card pill
    # stayed grey — a silent miss looked identical to a clean run (same bug as
    # vantura_churn / the captainship bonuses above). Its runner now calls
    # publish_done; this line is what makes that call land on the card.
    "b2b_metrics": "b2b-metrics",
    # Onboarded B2B offices (office_onboarding) run as their OWN scheduler entries
    # (jamis_metrics -> b2b_metrics.runner --office jamis) but belong on the ONE
    # consolidated B2B Metrics card, same as the D2D per-office feeds map to
    # office-metrics above. They're already in b2b_metrics.offices.ORDER (via
    # _merge_onboarded), so the card's re-run buttons already list them — this line
    # just routes their pill to that card and stops hub_coverage from
    # auto-registering a standalone library card (Megan 2026-08-02: "the 1 hub card
    # says who they are running for"). Add an onboarded office = one line here.
    "jamis_metrics": "b2b-metrics",
    "luke_metrics": "b2b-metrics",         # 2026-10-06, Luke Baldwin, same card
    "valeria_metrics": "b2b-metrics",      # 2026-10-08, Valeria Tristan, same card
    "darius_metrics": "b2b-metrics",       # 2026-12-23, Darius Sessions, same card
    "darius_knocks": "b2b-metrics",        # his knock boards (Raf's ownerville login)
    # Weekly Promotion Check-In posts BOTH its passes (Mon 6pm + 7:15pm final)
    # under report_id "promo_checkin", and that card counts them via daily_runs:2
    # (the 2-phase pill). The Mon/Final install-agent plists got scanned into their
    # OWN auto-registered cards (promo_checkin_mon / promo_checkin_final) — dupes of
    # the one card. Route them to it so hub_coverage stops recreating them (Megan
    # 2026-08-02: "these 2 promo checkins should be 1 phase card").
    "promo_checkin_mon": "promo_checkin",
    "promo_checkin_final": "promo_checkin",
    # B2B Dispositions runs on Lucy 2 (deploy/b2b_dispositions.sh, hourly 12-6pm +
    # 6:30 final). Its two launchd plists got scanned into standalone auto cards
    # (b2b_dispositions_hourly / _final) that landed on the WRONG (Lucy 1) profile —
    # dupes of the one real card "b2b_dispositions". Fold them into it (Megan
    # 2026-08-02: "these 2 run on lucy 2 but are on the lucy 1 profile").
    "b2b_dispositions_hourly": "b2b_dispositions",
    "b2b_dispositions_final": "b2b_dispositions",
    # Carlos's Sunday weekly per-rep dispositions (Lucy 2, 2026-09-28) ride his
    # existing knocks/dispositions card — Eve: "no hace falta que tenga card
    # propia en el hub, puede ir junto con los knocks que ya existen para
    # carlos". Its first run had already self-registered a library card.
    "weekly_knock_dispositions_carlos_b2b": "b2b_dispositions",
    # board_compare card RETIRED 2026-07-21 (Megan) — Eve hand-verifies the
    # automation instead; module kept for manual reruns but no Hub tile to publish to.
    "leaders_call": "leaders-call",
    # The 3 Monday reminder emails (11am/4pm/7:15pm) are their OWN card now —
    # "Promo Reminder Email" (promo-reminder-email, daily_runs {"0":3}) — split out
    # of the Leader's Call card 2026-08-02 (Megan). Each send publishes a success
    # here so that card's pill climbs 1/3 → 3/3 green. Leader's Call is now just
    # its deck (leaders_call above).
    "owners_call_reminder": "promo-reminder-email",
    "lobby_tv_promotions": "lobby-tv-promotions",
    # Fiber Owners email-distro sync: two orchestrator runs on Lucy 1 — Sat
    # 'post' (add owners + post departures for a 24h review) and Sun 'finalize'
    # (remove the approved departures). Neither report_id was mapped, so the
    # orchestrator ran them but never published — the card sat white forever.
    # Route both to the card so it greens on each run day (Megan 2026-08-02).
    "fiber_owners_distro_post": "fiber-owners-distro",
    "fiber_owners_distro_finalize": "fiber-owners-distro",
    # DD Thursday prep is one card now — "DD — Weekly Prep" (the dd_populate card,
    # daily_runs {"3":2}). dd_week_roll (rolls the week column) runs first, then
    # dd_populate (fills owners) — both publish here so the pill climbs 1/2 -> 2/2
    # green on Thursday (Megan 2026-08-02: "should these consolidate into 1 card").
    "dd_week_roll": "dd_populate",
    # New-Start Follow-Up's Saturday roll-call + nudges (and Sunday checklist)
    # run as their own launchd jobs, not the 4am batch. Each live pass publishes
    # here so the card's pill climbs as the passes land (Sat 4/4, Sun 1/1) —
    # without this line those runs post to Slack while the card stays white.
    "new_start_followup": "new-start-followup",
    "residential_rep_count": "residential_rep_count",
    # Sara+ issue escalation. This one runs every 5 min around the clock, so it
    # publishes ONLY when it actually escalates an issue (not on every tick) —
    # 288 heartbeat rows/day would bury the activity log. A quiet card here means
    # "no Sara+ issues reported", which is the normal, healthy state.
    "sara_down": "sara-plus-issues",
    # Lucy Broadcast: same 5-min poller shape — publishes only when a post
    # actually goes out, so a quiet card = nothing new to send.
    "lucy_broadcast": "lucy-broadcast",
    # Lucy's Happy New Year message (Megan 2026-12-30): set once, Slack delivers
    # it at each office's midnight. Publishes only when run by hand.
    "new_year_midnight": "lucy-new-year",
    "holiday_hours_ask": "holiday-hours-check",
    # Lucy Translate: 1-min poller — publishes only when a translation is
    # posted/updated, so a quiet card = no new Spanish posts.
    "lucy_translate": "lucy-translate",
    # Valentina's new-script show-up DM (Megan 2026-12-11): run.py publishes
    # on the 7 PM Central pass only (deploy/new_script_tracker.sh, Lucy 3).
    "new_script_tracker": "new-script-tracker",
    # Charter Uploads: 15-min tick on Lucy 1 -- publishes only when a tick
    # uploaded, handed over, read back or texted something.
    "charter_uploads": "charter-uploads",
    # Every per-office metrics feed publishes to the ONE consolidated card
    # (dashboard._office_metrics_card) — same as the Tableau trackers. The card's
    # per-office ✅/❌ checklist carries which office missed; the pill is the
    # batch-level light. Adding an office = a row in office_metrics/offices.py
    # + its orchestrator entry + one line here.
    "rashad_metrics": "office-metrics",
    "aya_metrics": "office-metrics",
    "cyrus_metrics": "office-metrics",
    "hammad_metrics": "office-metrics",
    "kash_metrics": "office-metrics",
    "salik_metrics": "office-metrics",
    "cody_metrics": "office-metrics",
    # drew: back 2026-09-28 on the consolidated card, not his own (Megan:
    # "he shouldn't get his own card. It should just be added to the one we
    # have"). The library row hub_coverage --sync had made for him was deleted.
    "drew_metrics": "office-metrics",
    "maxamad_metrics": "office-metrics",   # 2026-09-28, same card as everyone
    "jairo_metrics": "office-metrics",     # 2026-09-29, same card as everyone
    "jenny_metrics": "office-metrics",     # 2026-10-06, Jennifer Figueroa, same card
    "tre_metrics": "office-metrics",       # 2026-10-07, Tre Mitchell, same card
    "frank_metrics": "office-metrics",     # 2026-10-09, Frank Matos, same card
    "hasani_metrics": "office-metrics",    # 2026-10-20, Hasani Lynch, same card
    "steve_metrics": "office-metrics",     # 2026-10-20, Steve McElwee, same card
    "omar_metrics": "office-metrics",      # 2026-10-26, Omar Mohamad, same card
    "samuel_metrics": "office-metrics",    # 2026-10-21, Samuel Acay, same card
    "atef_metrics": "office-metrics",      # 2026-10-27, Atef Choudhury, same card
    "joseph_delgado_metrics": "office-metrics",  # 2026-10-29, Joseph Delgado, same card
    "jose_metrics": "office-metrics",      # 2026-10-28, Jose Velasquez, same card
    "aiden_metrics": "office-metrics",     # 2026-11-03, Aiden Atoori, same card
    "george_delgado_metrics": "office-metrics",  # 2026-11-12, George Delgado, same card
    "nigel_metrics": "office-metrics",     # 2026-11-06, Nigel Marshall, same card
    "oren_metrics": "office-metrics",      # 2026-11-06, Oren Shezaf, same card
    "miguel_metrics": "office-metrics",    # 2026-11-06, Miguel Zaragoza, same card
    "emiliano_metrics": "office-metrics",  # 2026-11-10, Emiliano (Milly) Villagrana, same card
    "natalia_metrics": "office-metrics",   # 2026-11-10, Natalia Gwarda, same card
    "hasan_metrics": "office-metrics",     # 2026-11-27, Hasan Salame, same card
    "vincent_metrics": "office-metrics",   # 2026-12-10, Vincent Dodson, same card
    "dana_metrics": "office-metrics",      # 2026-12-09, Dana Iverson, same card
    "alex_metrics": "office-metrics",      # 2026-12-11, Alex Haberlach, same card
    "alex_roberts_metrics": "office-metrics",  # 2026-12-31, Alex Roberts, same card
    "algemar_metrics": "office-metrics", # 2026-12-30, Algemar Kennel, same card
    "jean_metrics": "office-metrics",    # 2026-12-30, Jean Bueno, same card
    "zaid_metrics": "office-metrics",  # 2026-11-09, Zaid Arabiyat, same card
    "juan_metrics": "office-metrics",  # 2026-11-09, Juan Lucio, same card
    "starr_metrics": "office-metrics",     # 2026-11-04, Starr Rodenhurst, same card
    "sahil_metrics": "office-metrics",     # 2026-11-04, Sahil Multani, same card
    # nii + trang had self-registered their own Report Library cards; folded
    # onto the one card 2026-09-28 (Megan: "consolidate"). Their library rows
    # were deleted.
    "nii_metrics": "office-metrics",
    "trang_metrics": "office-metrics",
    # Rashad's other office-metrics variants (review post / order-log / churn pull)
    # — all consolidate under the single office-metrics card, not their own cards
    # (Megan 2026-07-27: "all metrics → 1 hub card like it was").
    "rashad_metrics_review": "office-metrics",
    "rashad_orderlog": "office-metrics",
    "rashad_churn": "office-metrics",
    # Churn variants that belong to an existing card, not their own.
    "vantura_churn_daily": "vantura-churn",
    "churn_eveliz_fix": "owners-metrics-churn",
    # frontier_opt: RETIRED 2026-08-23 (Megan: "we no longer use anything with
    # frontier"). Sunday agent uninstalled, on_scheduler false, and no frontier
    # card exists in either set. The module is kept for history / a one-off
    # `lucy rerun frontier_opt`; if that ever runs, the resolver registers it a
    # library card on the spot. Mapping removed — it named a card that is gone.
    "financial_report": "financial-pull",
    "brand_audit": "brand-health-audit",
    "social_inbox": "social-media-posting",
    "lucyeco_social": "lucyeco-social",           # deploy/lucyeco_social_rooms.sh (Lucy 3, 10 min)
    "lucyeco_social_weekly": "lucyeco-social-weekly",  # deploy/lucyeco_social_weekly.sh (Lucy 3, Fri noon)
    "alphalete_production": "alphalete-production",
    "tableau_screenshots": "tableau-screenshots",
    # The ~7am Box catch-up is its own card: it runs hours after the morning
    # trackers, so folding it into that card would leave one pill standing for two
    # runs that succeed or fail independently.
    "tableau_screenshots_box": "tableau-screenshots-box",
    "weather_alert": "lucy-weather-forecast",
    # Library reports run on their own LaunchAgent/rerun (not the 4am batch) and
    # mark themselves via run_library_report / their wrapper. Their Hub card id IS
    # the library id, so map it to itself so _cal_status matches (card goes green).
    "june_texas_de_brazil_monthly_competition": "june_texas_de_brazil_monthly_competition",
    # Car-Rides Cleanup: library card, 9 launchd passes a morning on Lucy 2.
    # Card id IS the library id, so map it to itself. Its wrapper publishes
    # each pass so the pill can climb 1/9 -> 9/9 (amber -> green).
    "car_rides": "car_rides",
    # Relay Archive: nightly 2am launchd job on Lucy 1 (wrapper publishes).
    "relay_archive": "relay_archive",
    # Weekly captainship reports: standalone LaunchAgents (Lucy 2 Mon/Tue, mini Tue)
    # that call publish_done from their wrapper. They ran fine for weeks but their
    # cards never went green — they were simply missing from this map, so Megan had
    # no way to tell a successful run from a silent miss (2026-07-14).
    # carlos_captainship_bonus + carlos_captainship_headcount: RETIRED
    # 2026-09-28 (cc571fe removed both cards); their map entries went with
    # them so the card check does not point at cards that no longer exist.
    "raf_captainship_bonus": "raf-captainship-bonus",
    # STF Field Check: standalone 11pm LaunchAgent on the mini that calls
    # publish_done from deploy/stf_field_check_11pm.sh — map so the card pill
    # reflects the real run (else it stays grey like the captainship bonuses did).
    "stf_field_check": "stf-field-check",
    # Resume Pushing: standalone Lucy 2 LaunchAgent firing every 10 min,
    # 8am-10pm Mon-Fri. It was missing here, so ~84 clean runs a day looked
    # identical to a silent miss (same bug as the captainship bonuses above).
    # Its wrapper publishes FAILURES every time but SUCCESS only once a day —
    # publishing all 84 would add ~2.5k rows/month to Hub Activity and slow
    # every dashboard/digest read for one report's heartbeat.
    # Still runnable (merged into applicant_push 2026-08-10, but the entry is kept
    # so `lucy rerun resume_pushing` works) and it still publishes — 2026-08-21
    # success. Its hyphenated card went away after 2026-08-04; every run since has
    # landed on the library card `resume_pushing` via the phantom guard, so that
    # is the card this should have named all along.
    "resume_pushing": "resume_pushing",
    # applicant_push: the unified batch + OAT-leftovers push (office 11580) that
    # supersedes resume_pushing + oat_processing on one warm CDP session.
    "applicant_push": "applicant-push",
    # Same flow, second office (Atef, 23467 — added 2026-08-26). ONE launchd job
    # alternates the two offices tick by tick, but each publishes to its OWN card
    # so a wedge on one office never shows the other green (or red).
    "applicant_push_atef": "applicant-push-atef",
    # applicant_sync_morning: the 4am phase of the SAME card as the 8pm evening
    # phase ("Applicant Tracker Sync", daily_runs 2 — orange after morning,
    # green after evening). Unmapped, resolve_card auto-created a SECOND library
    # card off its display_name, so the Hub carried two cards for one report:
    # the auto one going red on a failed 4am, and the real one staying white
    # because only the module's own log_completed feeds it (Megan 2026-08-18).
    # Pairs with run.py skipping its log_completed under the orchestrator —
    # without that the morning would write BOTH rows and turn a 2-run pill green
    # on its own, hiding a missed 8pm. [[reference_phase_pill_id_match]]
    "applicant_sync_morning": "applicant-tracker-sync",
    # Curated so runs land on the real Recruiting card instead of the bare
    # library card self-registration made on 2026-08-24 (report_id and card id
    # differ by an underscore vs a hyphen, which is exactly the mismatch that
    # leaves a pill stuck). [[reference_phase_pill_id_match]]
    # ONE CARD, TWO PASSES (Megan 2026-08-25). The 'Owner Chat Texts → iMessage
    # owner chats' card covers both morning passes — 7:30 trackers PDF, 7:45 WOW
    # board — but each pass runs under its OWN report_id, and neither slug-matches
    # the card id. So the resolver registered them as two separate library cards
    # and the real card never received a single row: it read "scheduled 7:30 AM,
    # no run logged" on the Hub's Needs-attention list EVERY morning, including
    # 8/25, when both passes had in fact delivered (trackers 07:35 success, board
    # 09:38 success after its data-gate hold cleared). A card that can only ever
    # say "no run logged" trains you to ignore that line, which is the one line
    # that has to mean something. Both ids point at the one card; the later pass
    # closes it, same as any other multi-pass card.
    "owner_chat_texts_trackers": "owner-chat-texts",
    "owner_chat_texts_board": "owner-chat-texts",
    "owner_chat_texts": "owner-chat-texts",
    # 2nd Round Daily Update Post: ONE card for every office (Megan 2026-10-26).
    # Each office's 5pm run lands here under its own Report Name; phase_runs
    # counts them, so the pill is green only when every office posted.
    "raf_daily_update": "2nd-round-daily-update-post",
    "daily_update_omar": "2nd-round-daily-update-post",
    # Colten's org board: the 7am send and the Run button's dry run are one card.
    "southshore_org_board": "southshore-org-board",
    "southshore_org_board_dry": "southshore-org-board",
    # gap_alerts self-reports via hub_activity under the card id, but a `lucy
    # rerun gap_alerts` publishes under the SCHEDULE id — both have to land on
    # the one card or the Hub grows a hyphen/underscore twin.
    # The ICD credit-check poster runs on its own 10-minute LaunchAgent, so
    # the orchestrator never sees it. Without this entry a clean run and a
    # silent miss look identical on the Hub -- and for THIS report a silent
    # miss means an office's alerts stopped and nobody noticed, which is the
    # exact failure it exists to prevent.
    "icd_alerts_poster": "icd-alerts-poster",
    "gap_alerts": "gap-alerts",
    # weather_alert: Slack-only, no Hub card → not published.

    # THE HOURLY TRACKER SETTLE SWEEP IS ONE JOB, NOT FIVE (Megan 2026-08-30:
    # "consolidate"). Cadence has no interval vocabulary, so retrying hourly
    # 8:30am-2pm needs one schedule_config entry per slot — but five near-identical
    # auto-registered cards is exactly the Hub clutter that makes a real red pill
    # easy to skim past. All five publish to the ONE card, which therefore shows
    # five runs a day (the last one wins the pill, which is the right answer: it
    # is the pass that decides whether anything is still held).
    #
    # The card id keeps its "_am" suffix because it already carries this
    # report's run history; renaming it would orphan that. Its DISPLAY name is
    # curated in hub_coverage._REPORT_CARD_COPY and drops the hour entirely.
    "tableau_screenshots_settle_0830": "tableau_screenshots_settle_am",
    "tableau_screenshots_settle_09": "tableau_screenshots_settle_am",
    "tableau_screenshots_settle_0930": "tableau_screenshots_settle_am",
    "tableau_screenshots_settle_pm": "tableau_screenshots_settle_am",
    "tableau_screenshots_settle_12": "tableau_screenshots_settle_am",
    "tableau_screenshots_settle_13": "tableau_screenshots_settle_am",
    "tableau_screenshots_settle_14": "tableau_screenshots_settle_am",
    # Country Campaign Board afternoon catch-ups ride the main card.
    "program_daily_summary_catchup_13": "program_daily_summary",
    "program_daily_summary_catchup_15": "program_daily_summary",
    # Raf's commission sheet: one refresh entry per half hour Wed-Fri, ONE card.
    "commission_refresh_1000": "commission_refresh_0930",
    "commission_refresh_1030": "commission_refresh_0930",
    "commission_refresh_1100": "commission_refresh_0930",
    "commission_refresh_1130": "commission_refresh_0930",
    "commission_refresh_1200": "commission_refresh_0930",
    "commission_refresh_1230": "commission_refresh_0930",
    "commission_refresh_1300": "commission_refresh_0930",
    "commission_refresh_1330": "commission_refresh_0930",
    "commission_refresh_1400": "commission_refresh_0930",
    "commission_refresh_1430": "commission_refresh_0930",
    "commission_refresh_1500": "commission_refresh_0930",
    "commission_refresh_1530": "commission_refresh_0930",
    "commission_refresh_1600": "commission_refresh_0930",
    "commission_refresh_1630": "commission_refresh_0930",
    "commission_refresh_1700": "commission_refresh_0930",
    "commission_refresh_1730": "commission_refresh_0930",
    "commission_refresh_1800": "commission_refresh_0930",
    # Credico (Spectrum) pull on Lucy 4: one entry per 15 min Wed 13:00-15:55, ONE card.
    "credico_pull_1300": "credico_pull_1400",
    "credico_pull_1315": "credico_pull_1400",
    "credico_pull_1330": "credico_pull_1400",
    "credico_pull_1345": "credico_pull_1400",
    "credico_pull_1415": "credico_pull_1400",
    "credico_pull_1430": "credico_pull_1400",
    "credico_pull_1445": "credico_pull_1400",
    "credico_pull_1500": "credico_pull_1400",
    "credico_pull_1515": "credico_pull_1400",
    "credico_pull_1530": "credico_pull_1400",
    "credico_pull_1545": "credico_pull_1400",
    "credico_pull_1555": "credico_pull_1400",
    "credico_pull_thu_0900": "credico_pull_1400",
}


def _resolve_card(report_id: str, report_name: str = "", *, create: bool = True):
    """Resolve a report_id to its Hub card id via the self-registering resolver
    (curated _HUB_CARD -> slug-match an existing card -> auto-create a library
    card). Falls back to the curated map alone if hub_coverage can't import, so a
    resolver hiccup can never stop a run from reporting itself. create=False makes
    it read-only (no card is invented)."""
    try:
        from automations.day_orchestrator import hub_coverage
        return hub_coverage.resolve_card(report_id, report_name, create=create)
    except Exception:
        return _HUB_CARD.get(report_id)


def hub_card_id(report_id: str):
    """The Hub card id for an orchestrator report_id, or None (read-only)."""
    return _resolve_card(report_id, create=False)


def _ws():
    # The LAST hole (2026-09-04). A test that reaches the real worksheet is
    # always a mistake — every test that legitimately drives publish_running /
    # publish_done stubs `_ws` (see test_hub_publish_marking), so refusing here
    # cannot break one, and it stops a bypassed stub from appending a row to the
    # live Hub Activity log. Raising is right: both callers already wrap this in
    # try/except and degrade to "no Hub row", which is what a test wants anyway.
    from automations.shared import live_effects
    if live_effects.driven_by_a_test():
        raise RuntimeError(
            "hub_publish._ws() reached from a unit test — stub `_ws` (and see "
            "automations.shared.live_effects). Nothing was written.")
    return _fill._client().open_by_key(HUB_ACTIVITY_SHEET_ID).worksheet(HUB_ACTIVITY_TAB)


def _rows_since(day: str) -> list:
    """The log's runs from `day` (YYYY-MM-DD) on, as dicts. Newest rows only,
    never the whole log (see shared/hub_log)."""
    return hub_log.as_records(
        hub_log.tail_since(_ws(), dt.date.fromisoformat(day[:10]))[1])


#: User-column stamp for a run a PERSON queued on a Lucy (Hub play / `lucy rerun`).
#: Until 2026-10-05 these read "Mini (auto)", identical to a scheduled run, so the
#: didn't-run watcher (machine_digest._historical_expected) learned a SCHEDULE
#: from two Monday hand-reruns of a manual-only tool: ps_week_backfill and
#: production_breakdown both posted "didn't run today · usually starts ~17:00"
#: for tools no clock has ever fired. The watcher now skips rows carrying this.
RERUN_USER = "Mini (rerun)"


def publish_running(report_id: str, report_name: str, *, manual: bool = False,
                    who: str = ""):
    """Append a 'started' row so the Hub shows this mini run as RUNNING (yellow),
    live, from ANY machine's Hub — the dashboard already reads these rows
    (_hub_active_runs) with a 2h staleness guard. Returns the RunID to hand to
    publish_done (which flips this same row running->done in place), or None if the
    report has no Hub card / the write failed. Best-effort — never raises.

    `manual=True` means A PERSON started this run: the row is stamped RERUN_USER
    (so it never teaches the watcher a schedule), and only then does the report's
    open alert thread get the :pending: mark (see _mark_working)."""
    card = _resolve_card(report_id, report_name)
    if not card:
        return None
    run_id = uuid.uuid4().hex[:12]
    try:
        _ws().append_row(
            [run_id, dt.datetime.now().isoformat(timespec="seconds"), card,
             report_name, RERUN_USER if manual else "Mini (auto)",
             _activity_machine(), "", "started", ""],
            value_input_option="RAW")     # column shape matches dashboard.HUB_ACTIVITY_HEADERS
        if manual:
            _mark_working(report_id, who)
        return run_id
    except Exception:
        return None


def _mark_working(report_id: str, who: str = "") -> None:
    """A PERSON just re-ran a report with an OPEN alert thread → react :pending:
    on that thread's post (Eve 2026-08-17).

    Two people pull these tickets off the channel list, and without this both can
    start on the same one. `scan=False` keeps it free: local index only, so a
    report start never costs a Slack read.

    A MACHINE STARTING A REPORT IS NOT SOMEBODY WORKING IT (Megan 2026-08-20).
    This used to run on every publish_running, on the premise that "re-running a
    broken report IS someone working the ticket — usually the fix Claude was just
    asked for". True when a re-run meant a human clicking Run Now; not true of
    what actually calls publish_running now — the 4am loop (_attempt_report),
    every auto-retry, the standalone LaunchAgents on their own clocks, and worst
    of the four, _sync_hub_pills, which opens a pill for every non-terminal
    report on every pass INCLUDING ones merely waiting on data or a not_before
    clock with nothing executing at all. The channel filled with ⏳ on threads
    nobody had touched, which is worth no more than no mark at all: you can't
    tell what is really being worked.

    The callers that mean a person now say so with manual=True — a `lucy rerun`
    queued by a human (mini_control._action_rerun) is the live case. Anything a
    machine schedules leaves the thread unmarked, which is correct: it is still
    open and still nobody's.

    WHO, BY NAME (Megan 2026-12-13: "make sure it is the correct person marked
    working on it - you should know based on the machine"). `who` is the queue
    row's By column, which the queuing machine fills in (mini_control.enqueue).
    It goes in the thread as "Working on it -- Megan", the line Lucy 4's screen
    reads; without it every rerun's ⏳ showed as "someone". Not a plain name
    (the Hub, a watchdog) = no line, never a guess."""
    try:
        from automations.shared import incident_thread as inc
        inc.mark_working(report_id, scan=False,
                         note=inc.working_note_for(who), note_once=True)
    except Exception:  # noqa: BLE001 — never raise into a starting run
        pass


def publish_heartbeat(run_id: str) -> bool:
    """Re-stamp an open 'started' row's Started At (col 2) to now so its yellow
    pill stays LIVE past the Hub's 2h staleness window (dashboard.HUB_STALE_AFTER)
    — for a report the orchestrator is still working hours later (e.g. a board
    waiting on its not_before, or a Tableau report retrying while data lands).
    Only touches a row we opened (matched by RunID) and never its Status/Ended At.
    Best-effort — never raises. Returns True if a row was re-stamped."""
    if not run_id:
        return False
    now = dt.datetime.now().isoformat(timespec="seconds")
    try:
        ws = _ws()
        row = hub_log.find_run_row(ws, run_id)
        if not row:
            return False
        ws.update([[now]], f"B{row}", value_input_option="RAW")   # Started At
        return True
    except Exception:
        return False


def final_status(report_id: str, ok: bool) -> str:
    """The status to close a run's pill with: 'success' | 'partial' | 'failed'.

    A report that fans out to many parts (the Tableau trackers post to 5 Slack
    channels) can land MOST of them and miss one. Closing that red is wrong — a
    red pill on a report that mostly worked teaches people to ignore red. If the
    report wrote a manifest saying some parts succeeded and some failed, this
    returns 'partial' (the Hub colours it orange). Reports that don't record
    `succeeded` are unaffected: they still resolve to plain success/failed."""
    if ok:
        return "success"
    try:
        from automations.shared import run_manifest
        return run_manifest.outcome(report_id) or "failed"
    except Exception:      # noqa: BLE001 — status must never break the run
        return "failed"


def incomplete_status(report_id: str) -> str:
    """Pill status for a run the orchestrator marked INCOMPLETE (it RAN, but did
    not deliver everything). NEVER 'success'.

    WHY (Megan 2026-08-20): this used to return 'success' unless the report's
    manifest explicitly recorded a partial outcome. daily_metrics posted 8 of 9
    metrics, its manifest recorded nothing, so an INCOMPLETE run published GREEN
    — and because publish_done auto-resolves an open incident on 'success', Lucy
    also posted "RESOLVED. It just ran clean." while New Internet ABP % was
    still missing. A card cannot read done while a section is missing, and a
    missing section cannot close its own ticket.

    'partial' (orange) is the floor now. The manifest is still consulted so a
    report that records something finer can override, but the default for
    INCOMPLETE is partial, not green — and 'partial' is not 'success', so
    publish_done leaves the incident thread OPEN."""
    try:
        from automations.shared import run_manifest
        outcome = run_manifest.outcome(report_id)
        if outcome in ("partial", "failed"):
            return outcome
    except Exception:      # noqa: BLE001 — status must never break the run
        pass
    return "partial"


def _card_is_shared(report_id: str, card: str) -> bool:
    """Does any OTHER report_id publish to this card? Then a success row on it
    is not, by itself, proof that THIS report ran."""
    return any(rid != report_id and c == card for rid, c in _HUB_CARD.items())


def ran_ok_today(report_id: str, day: str = "", report_name: str = "",
                 after: str = "") -> bool:
    """Did THIS REPORT's card already record a successful run today, from any
    machine? Read-only; False on any error.

    WHY (Megan 2026-08-30). Several reports run BOTH in the 4am flow and from a
    standalone launchd agent kept as a backstop. b2b_metrics is the live case:
    its 7:45 agent posted the full 9-section thread at 7:56, while the flow copy
    sat gated behind vantura_churn and never ran — so the noon backstop retired
    the flow copy MISSED_NOT_READY and #claudecorrections got "didn't run today"
    about a report that had been out for four hours. Two days running.

    The orchestrator only ever knew about its OWN copy. The Hub Activity log is
    the one place that sees both, because the standalone wrapper publishes there
    too, so this answers "did the REPORT run" rather than "did MY run of it run".

    `after` (an ISO timestamp, the orchestrator's own last attempt): only a
    run that STARTED after it counts — "was it fixed since it failed", not
    "did it ever go green today" (mobrium_list 2026-12-04, see run.py
    _adopt_rerun_fixed_deps).
    """
    try:
        import datetime as _dt
        card = hub_card_id(report_id)
        if not card:
            return False
        # SHARED CARD (2026-10-15, dd_bulletin went out $0-blocked). dd_week_roll
        # publishes to the dd_populate card on purpose (one "Weekly Prep" pill,
        # 1/2 -> 2/2). At noon the backstop asked "did dd_populate run?", found
        # the 09:20 ROLL's success row on that card, adopted populate DONE — and
        # populate never ran: the new 10.11.26 column stayed empty and the
        # bulletin hard-blocked all day. On a shared card only a row carrying
        # THIS report's name counts; with no name to compare, it can't be proven.
        shared = _card_is_shared(report_id, card)
        if shared and not report_name.strip():
            return False
        want = report_name.strip().casefold()
        day = day or _dt.date.today().isoformat()
        for r in _rows_since(day):
            if str(r.get("Report ID") or "").strip() != card:
                continue
            if not str(r.get("Started At") or "").startswith(day):
                continue
            if after and str(r.get("Started At") or "")[:19] <= after[:19]:
                continue
            if shared and str(r.get("Report Name") or "").strip().casefold() != want:
                continue
            if str(r.get("Status") or "").strip().lower() in ("success", "done"):
                return True
    except Exception:  # noqa: BLE001 — never let a lookup change a verdict
        return False
    return False


def _card_shared(report_id: str, card: str) -> bool:
    """Does another report publish to `card` as well?"""
    if any(c == card and rid != report_id for rid, c in _HUB_CARD.items()):
        return True
    # The card is named after a DIFFERENT report that publishes to it itself.
    return card != report_id and _display_name(card) is not None


def _name_key(name) -> str:
    """Letters + digits only: b2b_metrics' own agent publishes "B2B Metrics →
    office channels" while the config says "->"; both must read as one name."""
    return "".join(ch for ch in str(name or "").lower() if ch.isalnum())


def _display_name(report_id: str):
    """The name the orchestrator publishes `report_id` under, or None."""
    try:
        from automations.day_orchestrator import registry
        rep = registry.resolve_report(registry.load_config(), report_id)
        return (rep.display_name or "").strip() or None if rep else None
    except Exception:  # noqa: BLE001
        return None


def _find_open_row_for_card(ws, card: str, report_name: str = ""):
    """Row index (1-based) of the most-recent OPEN 'started' row for `card` — one a
    publish_running opened and never closed (Status col 8 == 'started', Ended At
    col 9 empty). Lets a standalone wrapper pair its start/end WITHOUT threading a
    RunID through shell: it publish_running's at the top, then its existing
    publish_done (no run_id) finds and closes that same row here. Returns None if
    no open row (→ publish_done appends a fresh finished row, the old behaviour).

    Matched on `report_name` too, because a card can now carry SEVERAL reports
    (Megan 2026-08-25: the three new-start steps share new-start-onboarding).
    Blue Ink's wrapper publish_running's at 7:30 Monday and stays open for the
    best part of an hour, straddling the Headshot Bot's 8:30 Monday post and its
    5-minute tick — on card alone, whichever finished first would close Blue
    Ink's row and stamp it with the wrong step's status. Callers that pass no
    name keep the old card-only behaviour."""
    try:
        # A run is closed within hours of opening; two days back is plenty.
        start, vals = hub_log.tail_since(
            ws, dt.date.today() - dt.timedelta(days=2))
    except Exception:
        return None
    hit = None
    for i, row in enumerate(vals, start=start):
        row = (row + [""] * 9)[:9]
        # cols: 0 RunID,1 Started,2 Report ID(card),3 Name,4 User,5 Machine,6 PID,7 Status,8 Ended
        if (row[2] == card and str(row[7]).lower() == "started"
                and not str(row[8]).strip()
                and (not report_name or row[3] == report_name)):
            hit = i                                 # keep the LAST match = most recent
    return hit


# How long this producer stays quiet after alerting about one report. It used to
# be "the rest of the day", which made a re-run's failure INVISIBLE: you fixed
# something, ran it again, it failed again, and the channel said nothing until
# tomorrow — the one thing Eve needs to see in the thread (2026-08-17). The reply
# is threaded, so it costs the channel nothing; the cooldown only stops a
# 5-minute job from calling in every tick (the thread itself already folds a
# same-day repeat into one edited status line).
_REALERT_AFTER_S = 45 * 60


def _why_path(report_id: str) -> "Path":
    """output/logs/.<report_id>-why, beside every other marker this repo uses."""
    return (Path(__file__).resolve().parents[2] / "output" / "logs"
            / f".{report_id}-why")


def _failure_reason(report_id: str) -> str:
    """One line saying WHY, if the report left one.

    A report knows why it failed; the alert did not carry it, so
    #claudecorrections only ever said "closed a run with status FAILED" and
    whoever read it had to go open the Hub card to learn anything. On
    2026-08-31 that turned "the 'Start Time' column is not on this tab — 31
    people cannot be scheduled" into a generic red alert nobody could act on
    (Megan: "when that's the error - it needs to say that").

    A report opts in by writing output/logs/.<report_id>-why on its way down.
    Almost none ever did: of 59 of these alerts read on 2026-12-31, 58 named no
    cause. So without that file, the error line in the run's own log answers."""
    try:
        path = _why_path(report_id)
        line = path.read_text(encoding="utf-8").strip().splitlines()[0]
        return line[:300]
    except Exception:                                       # noqa: BLE001
        return _reason_from_log(report_id)


# A log this old belongs to some earlier run, and its error is not this one's.
_WHY_LOG_MAX_AGE_S = 15 * 60
# "pkg.module.SomeError: text" at the start of a line: how Python ends a traceback.
_ERROR_LINE_RE = re.compile(
    r"^(?:[A-Za-z_]\w*\.)*(?P<line>[A-Z]\w*(?:Error|Exception|Busy|Timeout|Problem)"
    r"(?::\s*\S.*)?)$")

# The line every deploy/ wrapper writes first: "[Wed Dec 30 ...] x START ...".
_RUN_START_RE = re.compile(r"^\[[^\]]+\] .*\bstart(?:ing)?\b", re.I)


def _log_is_for(name: str, report_id: str) -> bool:
    """Is output/logs/<name> a log of THIS report? The name minus its date, time
    and rerun-/orch- prefix has to BE the id: `raf_daily_update_day1` must not
    answer for `raf_daily_update`."""
    stem = re.sub(r"\.(launchd|log|out|err)", "", name.lower())
    words = [w for w in re.split(r"[-_.\s]+", stem)
             if w and not w.isdigit() and w not in ("rerun", "orch")]
    return words == [w for w in re.split(r"[-_]+", report_id.lower()) if w]


def _reason_from_log(report_id: str, now: float | None = None) -> str:
    """The last Python error in this report's newest log, or ''. Never raises."""
    try:
        import time
        now = time.time() if now is None else now
        logs = [p for p in _why_path(report_id).parent.glob("*.log")
                if _log_is_for(p.name, report_id)
                and now - p.stat().st_mtime <= _WHY_LOG_MAX_AGE_S]
        if not logs:
            return ""
        newest = max(logs, key=lambda p: p.stat().st_mtime)
        lines = newest.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in reversed(lines[-200:]):
            if _RUN_START_RE.match(line):
                break       # a day-long log: what is above is an earlier run's
            m = _ERROR_LINE_RE.match(line.rstrip())
            if m:
                return m.group("line")[:300]
    except Exception:                                       # noqa: BLE001
        pass
    return ""


def write_failure_reason(report_id: str, reason: str) -> None:
    """Leave the WHY for the next _alert_failure. Best-effort, never raises."""
    try:
        path = _why_path(report_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        if reason:
            path.write_text(str(reason).strip()[:300], encoding="utf-8")
        elif path.exists():
            path.unlink()                   # a clean run must not leave a stale why
    except Exception:                                       # noqa: BLE001
        pass


def _is_not_armed(report_id: str) -> bool:
    """Is this report DECLARED still-being-built (`not_armed: true`)?

    Reads the registry raw, so an on_scheduler:false entry — which is what a
    half-built report usually is — is still seen. Accepts the underscored
    registry key and the hyphenated Hub card id alike, because this function is
    called from both spellings' worlds.

    Best-effort and fail-OPEN: any trouble reading the config returns False, so
    an unreadable registry makes a report noisy, never silent. Silence is the
    expensive direction here."""
    rid = (report_id or "").strip()
    if not rid:
        return False
    try:
        from automations.day_orchestrator import registry
        raw = (registry.load_config().raw.get("reports", {}) or {})
    except Exception:  # noqa: BLE001 — never let a config hiccup mute an alert
        return False
    if (raw.get(rid) or {}).get("not_armed"):
        return True
    # The Activity log writes the CARD id (rc-contact-sync); the flag lives on
    # the registry key (rc_contact_sync). Match either way round.
    under = rid.replace("-", "_")
    if (raw.get(under) or {}).get("not_armed"):
        return True
    for key, rep in raw.items():
        if not (rep or {}).get("not_armed"):
            continue
        if key.replace("_", "-").strip("-") == rid:
            return True
    return False


def _alert_failure(report_id: str, report_name: str) -> None:
    """Post a failure alert to #claudecorrections-and-requests when a report
    closes 'failed' — so a silently-failing standalone agent (whose wrapper
    doesn't alert on its own) gets seen, not just a red pill nobody's watching.
    A repeat lands as a reply in the SAME thread (incident_thread), throttled by
    _REALERT_AFTER_S. Best-effort — never raises into the run.
    The orchestrator opts out (alert_on_fail=False) — it sends its own richer
    failure summary with a paste-to-Claude block. (Megan 2026-08-02)

    Goes through incident_thread (Eve 2026-08-17): this is the THINNEST witness of
    a broken report — three lines and "open its Hub card" — and it fires first, so
    as a bare post it put a 4th near-identical BOX Order Log message in the channel
    ahead of the mini's full standalone alert 4 minutes later. As an incident it
    opens the thread only if nobody else has, and otherwise replies inside the one
    that's already there. failure- and standalone- share a subject, so which of
    them spoke first stops mattering.

    NEVER FROM A UNIT TEST (2026-09-04). test_probe_reason installs its fake
    hub_publish through sys.modules only, and `_publish_rerun_done` resolves the
    submodule through the PACKAGE ATTRIBUTE — so on a full-suite run the stub was
    bypassed and this fired for real, with report_id `r`, display name `R`. "R
    failed" then sat in #claudecorrections for a day as a report nobody could
    find, because there IS no report R. See automations/shared/live_effects."""
    from automations.shared import live_effects
    if live_effects.refuse_if_under_test(
            "post a failure alert for {!r}".format(report_id)):
        return
    # NOT ARMED YET (2026-09-04). A report still being built fails the same way
    # every day and none of it is news. TWO producers alert for one failure —
    # this one and the machine_digest watcher — so silencing a WIP report takes
    # both doors, and rc_contact_sync proved it: the thread carried this alert's
    # ":x: … closed a run with status FAILED on Lucys-MacBook-Neo.local" AND the
    # watcher's "didn't run clean on Lucy 2", for a report waiting on two
    # credentials. Declared in schedule_config; see machine_digest._not_armed_ids
    # for why it is a declaration and not a guess from on_scheduler.
    if _is_not_armed(report_id):
        return
    try:
        import time
        marker = _fail_marker(report_id)
        if (marker.exists()
                and (time.time() - marker.stat().st_mtime) < _REALERT_AFTER_S):
            return
        from automations.day_orchestrator import notify
        why = _failure_reason(report_id)
        notify.post_alert(
            f"❌ {report_name} failed",
            ([f"`{report_id}` closed a run with status **FAILED** on "
              f"{_activity_machine()}."]
             + ([f"*Why:* {why}"] if why else [])
             + ["Open its Hub card for the log, then re-run it."]),
            tag=f"failalert-{report_id}",
            incident=f"failure-{report_id}", label=report_name)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("")
    except Exception:
        pass


def expected_runs_today(report_id: str, day=None) -> int:
    """How many passes this report's Hub card declares for TODAY (1 if it isn't
    a multi-phase card). Read from the card's `daily_runs`, weekday-aware — the
    same declaration the Hub's own pill and calendar tile count against
    (dashboard._expected_runs).

    Never raises: an unreadable card answers 1, which is exactly today's
    behaviour and can only ever ALLOW a close, never invent one."""
    try:
        import datetime as _dt
        from automations import hub_cards
        day = day or _dt.date.today()
        card = hub_card_id(report_id)
        if not card:
            return 1
        rec = next((r for r in hub_cards.AUTOMATED_REPORTS
                    if r.get("id") == card), None)
        cfg = (rec or {}).get("daily_runs") or 1
        if isinstance(cfg, dict):
            return int(cfg.get(str(day.weekday()), cfg.get(day.weekday(), 1)))
        return int(cfg)
    except Exception:  # noqa: BLE001 — a phase count must never break a run
        return 1


def successful_runs_today(report_id: str, day: str = "") -> int:
    """How many SUCCESS rows this report's card already has today, from any
    machine. Read-only; 0 on any error.

    ran_ok_today answers the same question as a bool. This counts, because a
    two-phase report needs to know it is on pass 2 of 2 and not pass 1."""
    n = 0
    try:
        import datetime as _dt
        card = hub_card_id(report_id)
        if not card:
            return 0
        day = day or _dt.date.today().isoformat()
        for r in _rows_since(day):
            if str(r.get("Report ID") or "").strip() != card:
                continue
            if not str(r.get("Started At") or "").startswith(day):
                continue
            if str(r.get("Status") or "").strip().lower() in ("success", "done"):
                n += 1
    except Exception:  # noqa: BLE001
        return n
    return n


def _phase_complete(report_id: str) -> bool:
    """Has this report done ALL the passes it declares for today?

    WHY (Megan 2026-09-09, the leaders_call case). leaders_call is a two-phase
    Monday card — daily_runs {"0": 2}: the 2pm run pulls the campaigns and
    writes the tab, the 7:30pm --finalize pass builds the deck and posts it to
    #top-leaders-alphalete-org and #alphalete-gp-sales. Both phases publish
    `success`, and _clear_failure fired on the FIRST one. On 2026-09-08 that put
    two "RESOLVED. It just ran clean." posts in #claudecorrections (13:39 and
    14:34) for a Monday on which no deck reached either channel at all.

    Phase 1 finishing IS a real success — the Hub pill correctly climbs to 1/2,
    amber. It is not a DELIVERY, and only a delivery may close a ticket. Every
    daily_runs > 1 card had this; there are about twenty.

    Costs a Hub read only for those cards: a report declaring one pass a day
    answers True without touching the sheet, which is the overwhelming majority
    of publishes."""
    want = expected_runs_today(report_id)
    if want <= 1:
        return True
    got = successful_runs_today(report_id)
    if got >= want:
        return True
    print(f"[hub] {report_id}: pass {got} of {want} today — publishing the run, "
          f"NOT closing its alert thread. A phase that finished is not a report "
          f"that delivered.", flush=True)
    return False


def _fail_marker(report_id: str):
    """The "already alerted for this report" stamp. No date in the name any more
    — it is read as a COOLDOWN (see _alert_failure)."""
    from pathlib import Path as _P
    return (_P(__file__).resolve().parents[2] / "output" / "logs"
            / f".failalert-{report_id}")


def _clear_failure(report_id: str, report_name: str) -> None:
    """A run finished CLEAN → close the alert thread it left open and say so
    there, then clear the re-alert cooldown.

    WHY (Eve 2026-08-17): nothing closed an incident except the 4am orchestrator
    (for reports inside its loop) and the machine_digest watcher (standalone ones,
    hours later). Someone who read the alert, fixed the cause and re-ran the
    report from the Hub closed NOTHING — so the second person working the channel
    kept re-diagnosing problems that were already fixed, which is the exact cost
    Eve described. publish_done is the one place EVERY report's success lands, on
    every machine, so it is where the ✅ belongs.

    Clearing the cooldown matters too: after a fix, the NEXT break has to be able
    to speak immediately rather than waiting out a timer earned by the old
    problem — and since its thread was just closed, it correctly opens a fresh
    post. Best-effort: never raises into a good run.

    NEVER FROM A UNIT TEST, for the same reason as _alert_failure above and a
    worse consequence: this ✅s somebody's OPEN incident. A test that reaches it
    marks a real, unfixed problem as resolved."""
    from automations.shared import live_effects
    if live_effects.refuse_if_under_test(
            "close the incident for {!r}".format(report_id)):
        return
    try:
        marker = _fail_marker(report_id)
        from automations.shared import incident_thread as inc
        from automations.shared import delivery_check

        # RAN IS NOT DELIVERED (Megan 2026-09-09). This used to close the ticket
        # on the exit code alone, and for the 112 reports whose `verify` says
        # `not_configured` that is the entire evidence there was: the
        # orchestrator writes DONE "(unverified)", publishes success, and Lucy
        # says "RESOLVED. It just ran clean." leaders_call's deck never went out
        # on 2026-09-08 and its thread was greened twice.
        ok, verdict, why = delivery_check.may_close(report_id)
        if ok:
            inc.resolve_report(report_id, what=f"*{report_name or report_id}*")
            if marker.exists():
                marker.unlink()
            return
        if verdict == delivery_check.UNKNOWN:
            # Not silence: say so in the thread, once a day, and leave it open.
            # A ticket that just sits there with no explanation is how false red
            # gets ignored, which costs the same as the false green did.
            inc.note_delivery_unverified(report_id,
                                         what=report_name or report_id, why=why)
        else:
            print(f"[hub] {report_id}: ran clean but did NOT deliver ({why}) — "
                  f"its alert thread stays open.", flush=True)
        # The re-alert cooldown is NOT cleared on either of these paths. It is
        # cleared when a problem is fixed so the next break can speak
        # immediately; nothing has been fixed here.
    except Exception:
        pass


def publish_done(report_id: str, report_name: str, status: str = "success",
                 run_id: str | None = None, *, alert_on_fail: bool = True,
                 user: str = "Mini (auto)",
                 clear_failure: bool = True) -> bool:
    """Mark a run finished on the Hub. If `run_id` (from publish_running) is given,
    UPDATE that 'started' row in place (Status col 8 + Ended At col 9) so the card
    flips running->done and doesn't leave a dangling yellow pill. With no run_id,
    close the most-recent OPEN started row for this card if one exists (a standalone
    wrapper that publish_running'd at its start), so it too shows a running->done
    pulse; only if there's no open row do we append a fresh finished row (the
    reverify / no-prior-start path). Returns True if the Hub was touched, False if
    the report has no Hub card. Best-effort — never raises.

    `clear_failure=False` publishes the run but leaves any open incident ALONE.
    For a run that deliberately delivered nothing — a --dry-run, or one of the
    repair handles that only acts with --post. Those exit 0 because they worked,
    not because the problem is fixed, and the ✅ they used to drop said the
    opposite: on 2026-09-01 a DRY run of box_order_log_tier_backfill closed
    `drop-box-order-log` at 08:05, thirteen minutes before the board it was
    testing actually reached the thread. Anyone reading the channel in between
    saw a resolved ticket over a hilo that was still short an image.

    `user` fills the User column on an appended row. It defaults to the mini so
    every existing caller reads exactly as before; the hand-run hook
    (shared/hub_autopublish.py) passes the real person, because "Mini (auto)" on
    a row someone typed on their laptop sends you to the wrong machine."""
    card = _resolve_card(report_id, report_name)
    if not card:
        return False
    # Tell the hand-run hook this run already reported itself, so it cannot add
    # a SECOND row and fill a daily_runs>1 pill off a single pass.
    try:
        from automations.shared import hub_autopublish
        hub_autopublish.mark_reported()
    except Exception:   # noqa: BLE001
        pass
    now = dt.datetime.now().isoformat(timespec="seconds")
    try:
        ws = _ws()
        row = None
        if run_id:
            row = hub_log.find_run_row(ws, run_id)
        else:
            row = _find_open_row_for_card(ws, card, report_name)  # pair a wrapper's start/end
        if row:
            ws.update_cell(row, 8, status)                        # Status
            ws.update([[now]], f"I{row}", value_input_option="RAW")   # Ended At
        else:
            ws.append_row(
                [uuid.uuid4().hex[:12], now, card, report_name, user,
                 _activity_machine(), "", status, now],
                value_input_option="RAW")
        # A hard failure alerts Slack (deduped) so it can't fail silently. Only
        # 'failed' — NOT 'partial' (mostly worked) or 'skipped'/'scanned' (healthy
        # no-op). The orchestrator passes alert_on_fail=False (its own summary).
        if alert_on_fail and str(status).lower() == "failed":
            _alert_failure(report_id, report_name)
        elif str(status).lower() == "success" and clear_failure:
            # …and a clean run CLOSES whatever thread the last failure opened —
            # including a re-run someone kicked off by hand from the Hub, which
            # is how most of these actually get fixed. Runs for the orchestrator
            # too: it closes its own carry-overs at the end of the batch, and
            # closing an already-closed incident is a free local no-op.
            #
            # Unless the caller says this run delivered nothing (clear_failure
            # False) — see the docstring. A probe that exits 0 has proved the
            # code runs, not that the report is fixed.
            #
            # …or unless the report declares more passes today than it has done
            # (_phase_complete): leaders_call's 2pm tab fill is a genuine
            # success and publishes as one, but the deck it exists to send does
            # not go out until 7:30pm, and closing the ticket at 2pm is how
            # 2026-09-08 ended with two green checks and no deck.
            if _phase_complete(report_id):
                _clear_failure(report_id, report_name)
        return True
    except Exception:
        return False

def main(argv=None) -> int:
    """Mark a report DONE on the Hub from anywhere — including a run that never
    touched a Lucy.

        python -m automations.day_orchestrator.hub_publish --done <report_id> [...]
        python -m automations.day_orchestrator.hub_publish --done fiber_activations --status success

    WHY (Megan 2026-08-19): a report run BY HAND from her laptop really ran, but
    its Hub card stayed white — only the orchestrator (and the handful of modules
    that self-publish) ever calls publish_done, so a hand-run report looks like it
    never happened. On 2026-08-19 owner_showdown, daily_rep_breakdown and the d2d
    metrics all ran on her laptop and every one of those cards read as missing.

    This ONLY records that a run finished; it does not run anything. Use it after
    you have actually confirmed the report's output, never to silence a card.
    Display names resolve from schedule_config so the Hub row matches what the
    orchestrator would have written."""
    import argparse
    ap = argparse.ArgumentParser(prog="hub_publish")
    ap.add_argument("--done", nargs="+", metavar="REPORT_ID", required=True,
                    help="report_id(s) to mark finished on the Hub")
    ap.add_argument("--status", default="success",
                    help="success (default) or a failure status")
    ap.add_argument("--dry-run", action="store_true",
                    help="show what would be published, touch nothing")
    a = ap.parse_args(argv)

    try:
        from automations.day_orchestrator import registry
        cfg = registry.load_config()
    except Exception:  # noqa: BLE001 — names are a nicety, not a requirement
        cfg = None

    rc = 0
    for rid in a.done:
        name = rid
        if cfg is not None:
            try:
                r = registry.resolve_report(cfg, rid)
                if r is not None and getattr(r, "display_name", None):
                    name = r.display_name
            except Exception:  # noqa: BLE001
                pass
        if a.dry_run:
            print(f"[dry-run] would publish DONE: {rid} ({name}) status={a.status}")
            continue
        try:
            ok = publish_done(rid, name, status=a.status)
            print(f"{'✓' if ok else '·'} {rid} ({name}) -> {a.status}"
                  f"{'' if ok else '  [Hub not touched]'}")
            if not ok:
                rc = 1
        except Exception as e:  # noqa: BLE001
            print(f"✗ {rid}: {type(e).__name__}: {e}")
            rc = 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
