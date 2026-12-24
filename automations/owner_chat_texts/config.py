"""Which images text into which OWNER iMessage chats — Raf's 2026-08-23 ask.

    Alphalete owners - Real CHAT : all the trackers + the Org WOW sales board
    Knocking Chat A-Players      : the Org WOW sales board only
                                   (was the A-Team chat until Raf, 2026-09-28)
    Colten's A Players + SOUTHSHORE ORG : the Org WOW sales board only
                                   (Colten, 2026-10-07)

RUNS ON LUCY 1 — Messages there is signed in as alphaletereporting@gmail.com
(Megan 2026-08-23). This is a THIRD iMessage machine: Lucy 2 texts the B2B
tracker/disposition groups from `alphletegp`; do not merge the two — different
accounts, different chats.

Group names are resolved FRESH by name on every send (b2b_dispositions.
text_post.resolve_group — substring match, raises on 0 or 2+ hits, never stores
a GUID; see that module's docstring for why). The names below are exactly what
Raf typed; if the real chat names differ on Lucy 1, the first dry-run's
resolution error says so and this file is the one place to fix.

Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

from pathlib import Path

# The two chats, needles for resolve_group's substring match (AppleScript
# `contains`, case-insensitive). Real names per Megan's screenshots 2026-08-23:
#
#   "Alphalete Owners 🔥 - Real"    (NOT Raf's "…- Real CHAT" wording)
#   "Alphalete A-Team Chat🔥 🔥"
#
# The flame emojis are deliberately left OUT of the needles — emoji in an
# AppleScript literal is one more thing to escape — and the needles stop
# BEFORE the emoji so they match the real names as substrings. resolve_group
# raises on 2+ hits, so if a needle ever turns ambiguous the dry-run says so
# rather than texting the wrong room.
GROUP_OWNERS_REAL = "Alphalete Owners"
GROUP_A_TEAM = "Alphalete A-Team Chat"
# Raf 2026-09-28: everything Lucy posted to the A-Team (and Partners) chat
# moves to his new "Knocking Chat A-Players" room -- "all of it".
GROUP_KNOCKING = "Knocking Chat A-Players"

# Colten Wright 2026-10-07 (Slack DM with Megan + Eve): the board every morning
# in his own two org chats too. Lucy 1 is already a member of both (his
# screenshots; she texts "A Players" the ICD standings from this machine).
#
# "A Players" is pinned by its PEOPLE, not its name -- the exact destination
# the ICD poster already texts: ICD Relay workbook -> 'Office Channels' ->
# row `colten` -> 'Texts Approved JSON'. A bare "A Players" needle would also
# hit any other chat with that in its name. If Colten's group changes, update
# both places.
#
# Re-pinned 2026-11-21: +14407893938 left the chat and every text to it
# refused from 8am (WOW board + scoreboard). Now owner + his 2 A players,
# the standing pin rule; the trio is in no other chat on Lucy 1.
GROUP_COLTEN_A_PLAYERS = {
    "group": "A Players",
    "chat_guid": "any;+;9da0dbee269e4010a1fa0ebbe9a37e2f",
    "require_handles": ["+18176299630", "+17867976902", "+17863655377"],
}
GROUP_SOUTHSHORE_ORG = "SOUTHSHORE ORG"

# Routing. An entry is a chat-name needle, or a participant-pinned dest dict
# (text_post.resolve_dest).
TRACKER_GROUPS = [GROUP_OWNERS_REAL]
BOARD_GROUPS = [GROUP_OWNERS_REAL, GROUP_KNOCKING,
                GROUP_COLTEN_A_PLAYERS, GROUP_SOUTHSHORE_ORG]

# Carlos 2026-11-04: the same board in "NEW A Players", but AFTER the Verizon
# numbers land (~9:30 CT) so Nico's line is current. Its own later send
# (--only board_verizon, scheduler: owner_chat_texts_verizon_send); the 7:45
# rooms above are untouched. It NEVER sends without Verizon: if the numbers
# aren't in by the orchestrator's noon backstop, nothing goes out and the run
# retires MISSED (which alerts).
GROUP_NEW_A_PLAYERS = "NEW A Players"
# Carlos 2026-11-07 (Slack, OK'd by Raf): the owners chat gets the board at
# 7:45 with Nico's line still blank, so it gets it a SECOND time here, every
# day, once Verizon is in. Its caption says it's the update (the 7:45 one
# stays as is).
VERIZON_BOARD_GROUPS = [GROUP_NEW_A_PLAYERS, GROUP_OWNERS_REAL]
VERIZON_UPDATE_GROUPS = [GROUP_OWNERS_REAL]

# "All the Trackers" = exactly what #alphalete-sales carries each morning: the
# default org-wide set, in post order. Read from tableau_screenshots so a
# tracker added/retired there is added/retired here with no second list.
SOURCE_ORG = "alphalete"


def source_channel() -> str:
    """#alphalete-sales — the channel whose posted PNGs we forward."""
    from automations.tableau_screenshots.slack_post import ORG_CHANNELS
    return ORG_CHANNELS[SOURCE_ORG][0]


# PDF-only reorder: these trackers go to the END of the owners' PDF, in this
# order. #alphalete-sales keeps its own order. Carlos 2026-10-13: "NDS tracker
# the 3rd page and the b2b att tracker moved to the end" (NDS is already 3rd).
PDF_LAST = ["b2b_att_country"]


def tracker_specs() -> list:
    """The tracker specs to forward, in the PDF's page order: the channel's
    post order with PDF_LAST moved to the back."""
    from automations.tableau_screenshots import pages as pages_mod
    from automations.tableau_screenshots.slack_post import tracker_ids_for
    ids = tracker_ids_for(SOURCE_ORG, pages_mod.PAGES)
    ids = ([i for i in ids if i not in PDF_LAST]
           + [i for i in PDF_LAST if i in ids])
    return [pages_mod.by_id(i) for i in ids if pages_mod.by_id(i)]


# Downloaded PNGs + per-(item, day) `.sent` idempotency markers live here on
# Lucy 1. Own dir so nothing here can collide with tracker_texts (Lucy 2) or
# the mini's image caches.
OUTPUT_DIR = Path(__file__).resolve().parents[2] / "output" / "owner_chat_texts"


def tracker_caption(spec: dict, day) -> str:
    """Same label the Slack thread reply carries, minus the *bold* markers
    (iMessage would show literal asterisks)."""
    title = spec.get("title") or spec.get("id") or "Tracker"
    return "%s - %s %d" % (title, day.strftime("%b"), day.day)


# The 7:30 pass sends ONE PDF (Raf 8/23: "so it's not a bunch of messages").
# It waits for every routed tracker to be in the Slack thread; from this time
# (CST) on it stops waiting and sends what's there, naming the gaps in the
# caption — a broken tracker must not hold the post hostage all day.
PDF_PARTIAL_AFTER = "09:00"


def trackers_pdf_caption(day, missing) -> str:
    cap = "Country Trackers — %s %d" % (day.strftime("%b"), day.day)
    if missing:
        cap += "  (not posted yet: %s)" % ", ".join(missing)
    return cap


# LATE TRACKERS (Carlos 2026-10-13: NDS missing from the 9:00 PDF because
# Tableau was behind, and nothing ever sent it after). When the 9:00 PDF goes
# out partial, the trackers it was missing are written down; the separate
# `--only late` pass (scheduler: owner_chat_texts_late_send) texts them as a
# second, short PDF once they land in the Slack thread. Past this hour (CST)
# it stops waiting — a tracker that never posts isn't coming today.
LATE_CUTOFF = "16:00"


def late_pdf_caption(day, titles) -> str:
    return "Country Trackers — %s %d — late: %s" % (
        day.strftime("%b"), day.day, ", ".join(titles))


def board_caption(day) -> str:
    """Dated for the day the numbers are FOR — yesterday, same rule as the
    board email's subject (the board only carries completed days)."""
    import datetime as dt
    d = day - dt.timedelta(days=1)
    return "Alphalete Org WOW Sales Board %d/%d" % (d.month, d.day)


def board_update_caption(day) -> str:
    """The second board in a chat that already got the 7:45 one."""
    return "UPDATED with Verizon's numbers — " + board_caption(day)
