"""The 5 ATT Fiber captains + their tabs in the Cancel Rate workbook.

Adding / removing a captain = edit CAPTAINS only; run.py iterates it.

Tabs are resolved by TITLE, never by gid — a sandbox copy of the workbook
re-assigns every gid, so the gid here is reference-only (for logging and for
building the deep-link the Hub card shows).
"""
from __future__ import annotations

import os
from dataclasses import dataclass

# "Captainship Metrics Report - Cancel Rate" — the live workbook.
REAL_SHEET_ID = "1P95BxzlmLKkuvcL0gqjD9EfEHPLniGN-m4eE9UsPe_E"

# Sandbox = a duplicate of the real workbook, for practice runs only. The
# report writes to the LIVE workbook by default (Eve 2026-07-28: these tabs
# were created from scratch for this report, so there's nothing to protect) —
# --sandbox is the opt-in, not the other way round.
# Set CANCEL_RATE_SANDBOX_SHEET_ID to point at a different duplicate.
SANDBOX_SHEET_ID = os.environ.get(
    "CANCEL_RATE_SANDBOX_SHEET_ID",
    "1Je8W3Pv5sQ1GurNQeExBQBimzgDjN5gAxJq2o7P17-M")


def sheet_id(sandbox: bool = False) -> str:
    """Destination workbook — the live one unless `sandbox`. Env override wins
    (lets the Hub / scheduler retarget without a code change)."""
    override = os.environ.get("CANCEL_RATE_SHEET_ID", "").strip()
    if override:
        return override
    return SANDBOX_SHEET_ID if sandbox else REAL_SHEET_ID


@dataclass(frozen=True)
class Captain:
    slug: str    # --only value
    tab: str     # worksheet title in the Cancel Rate workbook
    gid: int     # worksheet id in the REAL workbook (deep-links / logging)
    team: str    # the Tableau "Captain's Bonus Teams" filter value


CAPTAINS: list[Captain] = [
    Captain("wayne", "Cancel Rate - Wayne (ATT Fiber)", 2129685820, "Wayne's Team"),
    Captain("starr", "Cancel Rate - Starr (ATT Fiber)", 957243792,  "Starr's Team"),
    Captain("chan",  "Cancel Rate - Chan (ATT Fiber)",  2086894353, "Chan's Team"),
    Captain("tony",  "Cancel Rate - Tony (ATT Fiber)",  797904270,  "Tony's Team"),
    Captain("sahil", "Cancel Rate - Sahil (ATT Fiber)", 367210987,  "Sahil's Team"),
    # 2026-09-02: las dos capitanias de fiber nuevas.
    Captain("pat",   "Cancel Rate - Pat (ATT Fiber)",   418983115,  "Pat's Team"),
    Captain("jess",  "Cancel Rate - Jess (ATT Fiber)",  2094760493, "Jess's Team"),
]

BY_SLUG = {c.slug: c for c in CAPTAINS}
SLUGS = [c.slug for c in CAPTAINS]

# ICDs who are WINDING DOWN — their row stays on the tab (the history is worth
# keeping) but they no longer come back from the Metrics view, so the run's
# "went dark" guard must not fail the report on them. Without this the report
# exits 1 every single morning for a permanent, correct blank — the trap
# country_sales_board documents at run.py:208 for this same set of people, and
# the one org_sales_board's daily compare already fell into.
#
# This list is DELIBERATELY per-name, never a blanket rule: an ICD who WAS
# producing and suddenly goes dark is exactly the signal the guard exists for
# (a dropped Captain's Bonus Teams filter, or a rename past the alias). Only
# add someone once you know they're on the way out.
#
# Remove a name here the day they come back and the guard covers them again.
INACTIVE_ICDS: dict[str, str] = {
    # Wayne's Team. Dropped out of the Metrics view 2026-08-10 (blank on BOTH
    # Cancel Rate and Activation Rate that morning, after 5 days flat at 0.00%
    # cancel / 100.00% activation). Already listed as an inactive rep absent
    # from the view in country_sales_board. Eve 2026-08-10: on the way out.
    "mason davis": "winding down — off the Metrics view since 2026-08-10 (Eve)",
    # Starr's Team. Same shape as Mason Davis: 0-30 sat flat at 0.00% for five
    # days (8/14-8/18), then 2026-08-19 both sections went blank at once — he
    # dropped out of the Metrics pull entirely, not a filter that broke. Backed
    # by the two-week zero rule the same morning: WE 08.09 and WE 08.16 both
    # closed at 0 on Starr's Fiber boxes (output/org_board_zero_two_weeks_
    # 2026-08-19.csv), so he came off the boards and is pinned in
    # new_owners/captain_gate.EXCLUDE["Starr"]. Row stays for the history.
    "jason strid": "winding down — off the Metrics view since 2026-08-19, "
                   "two-week zero rule (Eve)",
    # Sahil's Team. Third time this exact shape: 0-30 flat at 0.00% for five
    # days (8/15-8/19), then 2026-08-20 BOTH sections went blank at once — on
    # the Activation Rate tabs too (66.70% / 75.00% on 8/19, nothing since), so
    # he left the Metrics view itself, not one report's filter. He is on no
    # other captain's tab either, so it is not a move to another captainship.
    # Three closed weeks at 0 on the board (WE 08.02, 08.09, 08.16) and Eve had
    # already taken him out of the "Sahil's Captainship" group on 2026-07-30.
    # He was held out of the 2026-08-19 two-week-zero batch because his WE
    # 07.26 / 07.19 columns were BLANK, not 0 (new owner, no history yet) —
    # that is no longer true. This entry only stops the daily false ping; the
    # four-place removal (roster_remove x2 + captain_gate.EXCLUDE["Sahil"] +
    # distro_remove) is still pending Eve's call.
    "jeremiah minor": "winding down — off the Metrics view since 2026-08-20 "
                      "(pending Eve's call on the full two-week-zero removal)",
    # Tony's Team. Pinned out of the captainship 2026-08-19 (two-week zero
    # rule, new_owners/captain_gate.EXCLUDE["Tony"]). His 0-30 had already been
    # reading "No Data" every day since ~8/16 — present in the view, 0 cancels
    # of 0 sales — and on 2026-08-26 the 30-60 went with it: he is off the
    # Captain's Bonus Teams filter entirely now. Confirmed the same morning on
    # the sibling Activation Rate - Tony tab (same pull, same view): both boxes
    # blank for him too, while every other owner on the tab filled. Rows stay
    # for the history.
    "melik el jaiez": "off the captainship 2026-08-19 (two-week zero rule); "
                      "out of the Metrics view since 2026-08-26 (Eve)",
    # Starr's Team. Same thing one week later: OUT 2026-08-25 under the
    # two-week zero rule — 0 in both of Starr's boxes for WE 08.16 and
    # WE 08.23, taken off Starr's captainship distro
    # (captainship_drafts/config.py) and pinned in
    # captain_gate.EXCLUDE["Starr"]. Unlike the wind-downs above there was no
    # run of 0.00% first: he filled real numbers in all four boxes through
    # 8/25 (22.20% / 25.80%) and vanished on 8/26, which is what the removal
    # looks like from this report's side — the roster change IS the cause, so
    # there is no filter or alias to chase.
    "william sassenberg": "off the captainship 2026-08-25 (two-week zero "
                          "rule); out of the Metrics view since 2026-08-26 "
                          "(Eve)",
    # Chan's Team. Office 23576 (Illumane, Inc.) is CLOSED — Eve 2026-09-09
    # "she is shut down", logged in Terminated ICDs the same day and taken off
    # Chan's distro. Her row stays on the tab until the two-week zero rule or a
    # removal request (Eve's call). 2026-09-11 both of her boxes (0-30 and
    # 30-60) went blank and the run flagged her as unfilled — correct blank,
    # nothing left to sell into the window.
    "kimberly rodriguez": "office 23576 closed 2026-09-09, in Terminated ICDs "
                          "(Eve)",
    # Chan's (adopted from "Unassigned"). Office 23882 (Envision Collective)
    # CLOSED — Eve 2026-10-23: 0 sales WE 10.11 / 10.18, ownerville Office
    # Access gone the same day. Off the board (captain_gate.EXCLUDE["Chan"]) and
    # off shared/captainship_pins.ADOPTED, so his rows stop filling. Rows stay
    # for the history.
    "ja mosley": "office 23882 closed 2026-10-23, off Chan's captainship (Eve)",
    # Sahil's Team. Office 23082 (Sky Nova) CLOSED — Raf 2026-10-29: "He shut
    # down! Marcellus moved to Cleveland and is taking over." Off the board
    # (captain_gate.EXCLUDE["Sahil"]). Rows stay for the history.
    "brian tran": "office 23082 closed 2026-10-29, off Sahil's captainship (Raf)",
    # Sahil's Team. Office 22041 (Kaizen Solutions) CLOSED — Eve 2026-12-09.
    "andre burton": "office 22041 closed 2026-12-09, off Sahil's captainship (Eve)",
    # Tony's Team. Sells wireless only, so his New Internet rates ran out on
    # their own: 0-30 "No Data" 2026-09-11, then out of the Metrics view from
    # 9/12. He was kept OFF this list on purpose while he was still Tony's
    # ("no sacar a kobe", Eve 9/8) — that changed 2026-09-15, Eve: "kobe de
    # tonys", out of the captainship (captain_gate.EXCLUDE["Tony"], Tony's
    # distro). Still ICD 23238 with a Focus Report tab — off the captainship,
    # not the org. Rows stay for the history.
    "kobe cireus": "off Tony's captainship 2026-09-15 (Eve); out of the "
                   "Metrics view since 2026-09-12",
    # Pat's Team. Same shape as William Sassenberg: no run of 0.00% first —
    # he filled real numbers in all four boxes (0-30 / 30-60 on Cancel Rate
    # AND on the sibling Activation Rate - Pat tab) through Fri 2026-09-18 and
    # vanished from all four at once on 9/19. The roster change IS the cause:
    # he came off Pat's captainship 2026-09-08 under the two-week zero rule
    # (WE 09.06 and WE 08.30 both 0 in Pat's two fiber boxes, last sale
    # WE 08.23) — pinned in captain_gate.EXCLUDE["Pat"], off Pat's distro
    # (captainship_drafts/config.py, org_sales_board/distro_remove) and off
    # the boards (roster_sync, all_campaigns_board/roster). Tableau's
    # Captain's Bonus Teams filter only caught up on 9/19, so there is no
    # filter or alias to chase. Off the captainship, not the org — his card
    # stays in "ATT Fiber Owners". Rows stay for the history.
    "roberto luconi": "off Pat's captainship 2026-09-08 (two-week zero rule); "
                      "out of the Metrics view since 2026-09-19 (Eve)",
    # Wayne's Team. Office 21873 (Meridian, AR) fell off the AT&T Fiber roster
    # 2026-11-21; zero rule 2026-12-08 (0 in WE 11.29 + 12.06, last sale WE
    # 11.22), Eve OK — off the ORG SB, Wayne's Captain Team group and the
    # captainship_drafts distro (PUSH 8c8a4607f). Blank on both windows from
    # 12/9. Row stays for the history.
    "steven sykes": "off Wayne's captainship 2026-12-08 (zero rule, Eve); "
                    "off the AT&T Fiber roster since 2026-11-21",
    # Pat's Team. Zero rule 2026-12-08 (0 in WE 11.29 + 12.06), Eve OK — off
    # the ORG SB (PUSH 8c8a4607f) and the Country Sales Board (2026-12-10).
    # Blank on both windows from 12/10. Row stays for the history.
    "steven rogers": "off Pat's captainship 2026-12-08 (zero rule, Eve)",
    # Pat's Team. Zero rule 2026-12-16 (Eve): 0 in WE 12.06 and WE 12.13, last
    # sale WE 11.29. Blank on both windows. Row stays for the history.
    "francisco castillo": "off Pat's captainship 2026-12-16 (zero rule, Eve)",
}


# ON PAUSE, not off the captainship: the blank is expected for now, and
# paused_watch tells us if their sales come back. The number is the New Internet
# sales in ONE week that counts as "back".
PAUSED_ICDS: dict[str, int] = {
    # Pat's Team, office 23530. Gone from the Metrics view (every team, and the
    # owner dropdown) since 2026-12-10 while still selling a little: 3 / 9 / 1
    # in WE 11.29 / 12.06 / 12.13. Nobody could confirm he closed, so Eve
    # 2026-12-14: pause him, and say so if his sales go up again.
    "nigel gilbert": 5,
}


def is_inactive(name: str) -> bool:
    """Is this ICD a known wind-down, i.e. is a blank today EXPECTED?"""
    key = " ".join((name or "").split()).strip().lower()
    return key in INACTIVE_ICDS or key in PAUSED_ICDS


def blank_is_expected(name: str, slug: str) -> bool:
    """is_inactive, plus the two lists that already say who left: the roster's
    own removals (captain_gate.EXCLUDE, per captain) and Terminated ICDs. Until
    12/31 each removal had to be copied into INACTIVE_ICDS by hand, and the
    report posted every morning until somebody did."""
    if is_inactive(name):
        return True
    try:
        from automations.new_owners import captain_gate
        if captain_gate._excluded(slug, name):
            return True
        from automations.shared import terminated_icds
        return bool(terminated_icds.terminated_lookup()(name))
    except Exception:  # noqa: BLE001 -- can't tell: treat the blank as real
        return False
