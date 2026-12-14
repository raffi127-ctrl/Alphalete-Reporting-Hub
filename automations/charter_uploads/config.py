"""Charter (Spectrum) uploads -- Government ID + Sterling background report.

WHY (Megan 2026-12-07): Charter's Upload Documents has four required rows
(Photo, Background Check, Government ID, Privacy Notice). Photo already goes up
with the headshot bot (headshots/ov_upload._obcl_campaign) and the Privacy
Notice is the rep's own signature. The other two were done BY HAND on 11/30 and
12/2 -- nothing ran on 12/7 because nothing had been built. This is that build.

  * Government ID  <- the batch Alisson emails to reception after orientation:
                      a CamScanner LINK, one or more people per page, often the
                      SS card on the same page. Each person's photo ID is found
                      and cropped (never the SS card), checked a second time,
                      and only then uploaded.
  * Background Check <- the rep's own Sterling report PDF ("Order Result:
                      PASSED" + "Sterling - Elite" read off page 1).

Megan 2026-12-07: "Lucy should look for the ID email at 2pm and then every 15
min until it's sent. If it's not there at 2pm then she should post in this text
group that it hasn't been sent yet" -- and both pieces run on RAF'S ECO MACHINE
"so we know it's working".

resources/charter-onboarding-map.md is the click-by-click map.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OUT_DIR = REPO / "output" / "charter_ids"          # gitignored (personal IDs)

# --- the live switches. Off = read, decide and say; nothing is uploaded,
# ticked or texted. ---------------------------------------------------------
IDS_UPLOAD_LIVE = True     # Megan 2026-12-07: "look for the ID email at 2pm"
BG_UPLOAD_LIVE = True      # Megan 12/7 after all 14 went up from Raf's box: "turn it on"
TEXT_LIVE = True           # ...and "post in this text group that it hasn't been sent"

# --- when the ID email is looked for (Megan 2026-12-07) ---------------------
BG_FROM = dt.time(8, 0)              # Sterling reports: all working day
ID_CHECK_FROM = dt.time(14, 0)       # first look
ID_CHECK_EVERY_MIN = 15              # then every 15 minutes...
ID_CHECK_UNTIL = dt.time(20, 0)      # ...until it is in (or the day is over)

# The iMessage group the "not sent yet" text goes to (same group as the OBCL
# update: obcl_ov_sweep.snapshot.GROUP).
GROUP = "ORIENTATION CREW - Real"
NOT_SENT_TEXT = ("🪪 The new starts' ID email hasn't come in yet — Lucy will "
                 "keep checking every 15 minutes and upload them as soon as it "
                 "lands.")

# --- reading the IDs -------------------------------------------------------
MODEL = "claude-opus-5-5"
# What counts as a Government ID on Charter's row (Megan 11/30): a driver's
# license, state ID or passport. Never the SS card or a birth certificate.
PHOTO_ID_KINDS = ("drivers_license", "state_id", "passport", "learner_permit")
CROP_PAD = 0.035                     # of the page, around the model's box

# --- OwnerVille ------------------------------------------------------------
CHARTER_CAMPAIGN = "Charter Communications D2D - SCI"      # bid 316
ROW_GOV_ID = "Government ID"
ROW_BG = "Background Check"

# --- the Sterling report runs on the office's own computer -----------------
# Raf's ECO box holds Alphalete's Sterling login (it sends the BG invites) and
# its own OwnerVille: the 'charter_bg' office job (bg_job.py) is done there.
BG_OFFICE = "raf"
# A person handed over is not handed over again for this long, answered or
# not: each hand-over is a Sterling sign-in on Raf's box (and an emailed
# code), and a report that is not Passed yet will not be in 15 minutes either.
BG_RETRY_MIN = 180
# ...but an answer of "not on Charter" holds them back only this long: they
# are usually added later that day (run.bg_queue, Megan 2026-12-14).
BG_NOT_FOUND_RETRY_MIN = 30

# Privacy Notice: the rep signs it on Charter; Lucy ticks the OBCL box once
# its row reads "Uploaded" (Megan 12/7: "Yes, hourly"). Read only on OwnerVille.
PRIVACY_EVERY_MIN = 60


def day_dir(day: dt.date) -> Path:
    return OUT_DIR / day.isoformat()

# A person whose ID crop was REFUSED is cropped again on the next ticks, this
# many looks in all (run._found_for_mail). Megan 2026-12-14.
ID_LOOKS = 3
