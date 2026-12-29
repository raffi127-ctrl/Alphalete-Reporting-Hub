"""Owner Sales Hourly — settings.

Ask (Raf, Slack 2026-10-24, to Megan + Eve + Carlos): "Since a lot of owners
are getting their total units. On our 'alphalete owners' iMessage chat, once an
hour. Can we get an update on how many sales each owner is at please?"

SOURCE: the Lucy ECO relay ('Lucy Access App' workbook -> 'ICD Relay' tab ->
'Sales JSON', one row per office per day), read through
icd_sales_board.relay_read. It is the only place every office's live,
same-day sales land — the Org board only carries completed days. An owner whose
laptop agent is not installed has no row and is simply not on the list.

Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

from pathlib import Path

# The same chat owner_chat_texts sends the trackers into from Lucy 1
# ("Alphalete Owners 🔥 - Real"). Needle stops before the emoji; resolve_group
# raises on 0 or 2+ hits, so a renamed chat fails loud instead of texting the
# wrong room.
from automations.owner_chat_texts.config import GROUP_OWNERS_REAL as TEXT_GROUP
from automations.owner_chat_texts.config import GROUP_SOUTHSHORE_ORG
from automations.b2b_dispositions.config import TEXT_GROUP_ATT

# Colten Wright 2026-10-24 (Slack): the same list in his "SOUTHSHORE ORG" chat
# too, "we could just do SSO owners". Lucy 1 already texts that chat the board
# every morning. Its owners = the South Shore group on the Recruiting
# Dashboard (funnel_board.roster.SOUTH_SHORE_NAMES) — one list, so a South
# Shore add there lands here too. Each chat keeps its own "nothing changed"
# skip (`key` = the last-sent file name).
SSO_GROUP = GROUP_SOUTHSHORE_ORG

# Jairo Ruiz 2026-10-26 (Slack DM with Megan): the lines in his own
# "A PLAYERSSS" chat -- only A-Players and AMs are in it. Lucy 1 is a member
# (find_group 2026-10-26: exactly one chat, 16 people). The full name, not
# "A PLAYERS": that needle hits 6 chats. Eve the same day: the owners on
# Jairo's campaign, NDS -- so this chat gets NDS offices' sales for the owners
# on our Org board, not the South Shore list.
JAIRO_GROUP = "A PLAYERSSS"
JAIRO_CAMPAIGN = "nds"

# Carlos Hidalgo 2026-11-04 (Slack): the owners text in his "ATT B2B Leaders"
# chain once an hour, starting when the owners chat starts, titled with
# Alphalete in front. Same list as the owners chat, own "nothing changed" skip.
# The name lives in b2b_dispositions.config, like every other text to that chat.
CARLOS_GROUP = TEXT_GROUP_ATT
CARLOS_TITLE = "Alphalete Owner Sales Today"
# Nico Murrugarra's "Verizon" chat (21 people): Carlos 2026-11-07 wants the
# owners text there as ONE list like his ATT B2B Leaders, not the split pair.
# Pinned by its people (the name "Verizon" is far too common to look up), the
# same pins its knock board uses (icd_alerts Office Channels, office nicolas).
VERIZON_GROUP = {
    "group": "Verizon",
    "chat_guid": "any;+;0ead6e325c74485c913d4d950b25c3d2",
    "require_handles": ["+14698417861", "+19378236610"],
}

# Frank Matos's A-players chat (Megan 2026-11-09, the day he enrolled in Lucy
# ECO: "he also wants the owner scorecard in this group as well"): the owners
# chat's two texts, word for word, on the owners chat's cadence -- Alphalete
# then South Shore, each ending with both org lines -- exactly like Raf's
# knocking chat. Pinned by its people once Lucy is in it; None = not wired yet,
# and run.py skips the chat rather than guessing a name.
# The chat is "PEAK A PLAYERS" (15 people), pinned to Frank + Gregory Chevalier.
# The pin (chat_guid + require_handles) is NOT written here: it is read at run
# time from the same 'Office Channels' texts approval his knocks board uses
# (run.py: pinned_dest_for), so no phone number sits in the repo.
FRANK_OFFICE_KEY = "frank"
# Raf 2026-11-06 (#l10-alphalete, "Whole Org on chat on knocking A-players
# chat"): "Whatever the cadence of the Alphalete post is on the org chat, can
# we post it on our knocking report chat please? I want the office to see other
# guys crushing." The owners chat's text, word for word, on the owners chat's
# cadence (every :15 and :45) -- so it is NOT in HOURLY_CHATS. Same chat name
# alphalete_sales_board / gap_alerts text from Lucy 1.
from automations.owner_chat_texts.config import GROUP_KNOCKING as KNOCKING_GROUP

# South Shore owners who text into the SSO chat but are NOT on the Recruiting
# Dashboard's South Shore group (no AppStream office there), so they can't ride
# SOUTH_SHORE_NAMES. Colten 2026-10-30: "make sure Samuel is added to Southshore
# org owners post ... moving forward".
SSO_EXTRA = ["Samuel Acay"]

# Raf's ranked-but-not-counted line in the South Shore text (Raf 2026-11-04)
# is GONE since 2026-11-06 (Megan): he competes on the Alphalete text in the
# same chat now, counted there.

# SOUTH SHORE vs ALPHALETE (Colten 2026-11-06, Raf approved same day: "lets
# turn it on"). The SSO chat gets TWO texts on the same :45 -- its South Shore
# list, then the Alphalete list (our Org-board owners who are NOT South Shore),
# each with its own TOTAL, so the two orgs can see each other's number. Titles
# say which org is which; the South Shore one used to be "Owner Sales Today".
SSO_TITLE = "South Shore Owner Sales Today"
SSO_ALPHALETE_TITLE = "Alphalete Owner Sales Today"

# The two org lines under a TOTAL. The owners chat first kept one list with
# these under it (Megan 2026-11-06); later that day Raf had it split into an
# Alphalete text + a South Shore text, BOTH ending with these two lines.
ALPHALETE_ORG_LINE = "Alphalete Org. Total"
SSO_ORG_LINE = "Southshore Org. Total"
ALPHALETE_AVG_LINE = "Alphalete Avg / ICD"
SSO_AVG_LINE = "Southshore Avg / ICD"

# Relay office keys that are not in the alert-office table (icd_alerts.offices)
# but do relay sales. Raf's own office relays as `rafael_hidalgo`.
OWNER_FALLBACK = {
    "rafael_hidalgo": "Rafael Hidalgo",
    "raf": "Rafael Hidalgo",
    "samuel": "Samuel Acay",
}

# The office whose Spectrum sales are added to its AT&T (Raf 2026-12-23). The
# only one that sells Spectrum; the relay never carries it (run.spectrum_units).
SPECTRUM_OFFICE_KEY = "raf"

# HOW A NAME PRINTS on the text, when it is not how the roster spells it.
# Applied at the very last step (build_text) -- matching to the Org board, the
# South Shore split and the ICD Aliases all still use the roster name.
DISPLAY_NAMES = {
    "Nicolas Murrugarra": "Nico Murrugarra",     # Megan 2026-12-29: no "BDN"
}

# LISTED AT 0 BEFORE THEIR FIRST SALE. owner_totals lists only offices with a
# reading today, and a Verizon office's reading is its Slack tally -- which has
# nothing until a rep posts the list, while the relay drops all-zero reps.
# Megan 2026-11-07: "nico should be listed at 0 then on the sales text".
SHOW_AT_ZERO = ("nicolas",)

# ONE OFFICE RELAYING UNDER TWO KEYS. Since 2026-11-03 Raf's own MacBook (Lucy
# ECO, key `raf`) relays the same SaraPlus his Lucy 1 sweep relays as
# `rafael_hidalgo`; summed, the 9:50 PM text showed him at 52 for a 26-sale
# day (Megan: "Raf's sales are being doubled"). The old key is skipped for any
# day the new one has a reading; with no `raf` row the old row still counts.
SUPERSEDED_BY = {"rafael_hidalgo": "raf"}

# Raf 2026-11-04 (LUCY OWNERS CHAT): "an update every 30minutes" of the owners
# text. Only that chat: the plist fires at :15 and :45, and these chats -- which
# nobody asked to speed up -- still get one text an hour, on the :45.
HOURLY_CHATS = ("sso", "sso_alphalete", "jairo")
# One an hour too, but on the :15: the owners chat's first text of the day is
# 12:15, and Carlos asked to start when it starts.
HOURLY_ON_THE_15 = ("carlos", "verizon")

# EVERY 90 MINUTES (Raf 2026-12-11: "For alphalete org can we also drop down
# the positing to every 90minutes please?"). The owners chat's pair, plus the
# chats defined as "the owners chat's text on its cadence" (Raf's knocking
# chat, Frank's). Counted from 12:15 on the plist's :15/:45 passes: 12:15,
# 1:45, 3:15, 4:45, 6:15, 7:45, 9:15, 10:45 PM. A pass that starts a few
# minutes late still counts (anything inside the first 30 min of the slot).
EVERY_90_CHATS = ("owners", "owners_sso", "knocking", "knocking_sso",
                  "frank", "frank_sso")
EVERY_90_FIRST = (12, 15)        # (hour, minute) Central of the first text
EVERY_90_MINUTES = 90

# The selling day, Central. This is the guard the code applies, so a stray hand
# run at 9am texts nothing. weekday(): (first hour, last hour) inclusive.
# Carlos 2026-11-06: one more round an hour after the old last text (9:45 ->
# 10:45 PM), so the window runs to the 10 PM hour.
WINDOW = {
    0: (12, 22), 1: (12, 22), 2: (12, 22), 3: (12, 22), 4: (12, 22),
    5: (12, 22),
}

# What went out last, per day — a send with exactly the same numbers as the
# previous one is skipped (an unchanged list every hour is noise).
OUT_DIR = Path(__file__).resolve().parents[2] / "output" / "owner_sales_hourly"
