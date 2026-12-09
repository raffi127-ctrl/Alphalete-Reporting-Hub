"""Who gets each Promo Watch. The REPS on each watch are NOT here.

The GitHub repo is PUBLIC, so rep names never go in code: each watch's reps
live in column A of its own tab (tab title = the watch's title) in a private
Google Sheet, read every run. Adding or removing a rep = edit that tab.

  "Promo Watch — reps (private, Lucy reads it every morning)"
  owner alphaletereporting@ (the account every report's Sheets calls use),
  Megan can edit. Same pattern as recruiter_shoutouts' "Recruiter Team List".

Starting a watch = add a Watch below + a tab with that title in the Sheet.
Ending one = delete its Watch (the tab can stay).
"""
from __future__ import annotations

from dataclasses import dataclass

REPS_SHEET_ID = "1zFORWAUPcPiZFfSQDbGGIpLwMa-8I5mCcKUTJE1xuVU"
REPS_SHEET_URL = f"https://docs.google.com/spreadsheets/d/{REPS_SHEET_ID}/edit"

# resources/owner-slack-ids.md — both checked with users.info 2026-12-09.
RAF = "U045Z8N0ZQC"      # Rafael Hidalgo
TRANG = "U07JM5V0L1H"    # Trang Canavan (her AO account, not the FRESH SUCCESS one)
MEGAN = "U04G5HJBGFN"    # previews go to Megan only


@dataclass(frozen=True)
class Watch:
    key: str                 # --watch value + state-file key
    title: str               # top of the picture, the DM line AND the Sheet tab's title
    owner: str               # Tableau "ICD Owner Name (rep)" (upper-cased when matched)
    dm_users: tuple          # one group DM with all of these + Lucy
    note: str = ""


WATCHES = [
    # Raf 2026-12-09 (thread "Trangs Reps", @Eve @Megan): "Trang has somebody
    # that she wants to promote out, but I need to keep an eye on their churn.
    # Can I get a daily report of just these people's churn and cancel rate?
    # ... DM it to trang and I." The 9 names from his screenshot are in the
    # Sheet tab "Trang's Promo Watch", in his order.
    Watch(
        key="trang",
        title="Trang's Promo Watch",
        owner="TRANG CANAVAN",
        dm_users=(TRANG, RAF),
        note="Raf 2026-12-09: daily churn + cancel rate for the team Trang is promoting out.",
    ),
]

BY_KEY = {w.key: w for w in WATCHES}
