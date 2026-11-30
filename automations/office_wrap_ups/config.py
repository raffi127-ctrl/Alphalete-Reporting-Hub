"""Which offices to run, their channels, and the shared RingCentral line.

Channels come from the canonical roster (office_metrics.OFFICES) so there is
one source of truth — if an office's channel moves, this follows. The
RingCentral line + identity are reused from rc_contact_sync_raf (Dylan's line).
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Dict, List, Optional

# Reuse Dylan's RingCentral line + identity from the Raf report (one line for
# every office — Dylan 2026-10-21).
from automations.rc_contact_sync_raf import config as RAF

CONFIG_DIR = Path.home() / ".config" / "recruiting-report"

RC_BASE_URL = RAF.RC_BASE_URL
EXPECTED_OWNER_ID = RAF.EXPECTED_OWNER_ID
WATCH_EXTENSION_ID = RAF.WATCH_EXTENSION_ID
WATCH_LINE_LABEL = RAF.WATCH_LINE_LABEL
rc_creds = RAF.rc_creds

# Same wording as the Raf report (Dylan 2026-10-20).
SLACK_HEADER = ":telephone_receiver: Reps that didn\'t send wrap ups"

# Tag Dylan at the bottom of every reply so the morning post is readily visible
# to him (Dylan 2026-10-21). A Slack mention only works with the user's id FROM
# THAT WORKSPACE, so AO channels use his AO id and a different-workspace office
# (Trang → FRESH SUCCESS) uses his id there, keyed by the office's token file.
TAG_USER_ID = "U048V0YA5FC"  # Dylan Twaddle, AO workspace
TAG_USER_ID_CROSSWS = {
    # token file -> user id(s) to @-mention in that workspace. A string tags one
    # person; a list tags several. A mention only works with the id from THAT
    # workspace.
    "slack-token-freshsuccess": [
        "U0BHD2UK0TA",   # Dylan Twaddle, FRESH SUCCESS (Trang)
        "U09B65SUW5A",   # Zadrian Kessler, FRESH SUCCESS (Dylan 2026-11-12)
    ],
}

# The bold+italic standing instruction at the very bottom of every reply — one
# source, shared with the Raf report (Dylan 2026-10-21).
FOOTER = RAF.FOOTER

# The offices this report covers, by office_metrics.OFFICES key. The first 12
# are owners in Raf's captainship. Hammad + Salik share #elite-prime-sales.
# Oren (Omnia Management, #omnia-sales) added 2026-11-30 with his own RC line.
OFFICE_KEYS = ["haytham", "trang", "hammad", "jacob", "joseph", "kash",
               "rashad", "aya", "cyrus", "nii", "cody", "salik", "oren"]

# Offices whose wrap-up texts go out from a DIFFERENT RingCentral line than the
# shared Dylan line: office key -> (extension id, label). Same RC account, so
# Dylan's rc_autoread login reads them (verified 2026-11-30: ext 122 readable).
# Every office not listed here is checked against WATCH_EXTENSION_ID.
RC_LINES: Dict[str, tuple] = {
    "oren": ("932529017", "Omnia line (+1 682-688-6044, ext 122)"),
}

# Offices still in preview: even a --live run only PRINTS their post (no Slack)
# until Dylan approves the dry run. Remove a key here to roll it out.
# oren rolled out 2026-11-30 (Dylan approved the #omnia-sales TEST post).
PREVIEW_ONLY: set = set()

# Extra people tagged at the bottom of ONE office's post, on top of Dylan
# (same workspace as that office's channel). Dylan 2026-11-30: tag Jean Bueno
# on Oren's (U0CGHBU2W4T — the only "Jean Bueno" in the AO Slack).
TAG_EXTRA_BY_OFFICE: Dict[str, List[str]] = {
    "oren": ["U0CGHBU2W4T"],   # Jean Bueno
}

# The footer names the wrap-up number reps must add to the group chat, so an
# office on its own RC line needs its own footer (Dylan 2026-11-30: Oren's post
# must show 682-688-6044, not Dylan's 214 number). Others use FOOTER.
FOOTER_BY_OFFICE: Dict[str, str] = {
    "oren": ("*_TO NOT GET TAGGED HERE YOU MUST ALWAYS INCLUDE THE NUMBER USED "
             "FOR THE ORDER IN SARA AND THE WRAP UP NUMBER 682-688-6044 IN THE "
             "GROUP CHATS_*"),
}


def footer_for(office_key: str) -> str:
    return FOOTER_BY_OFFICE.get(office_key, FOOTER)


# Header prefix for a `--test` post (Dylan 2026-11-30: "mark it as a test").
TEST_PREFIX = ":test_tube: TEST — "


def rc_line(office_key: str) -> tuple:
    """(extension id, label) of the RC line this office's wrap-ups go out on."""
    return RC_LINES.get(office_key, (WATCH_EXTENSION_ID, WATCH_LINE_LABEL))

# Tableau "Owner Name" spellings to match per office, when they differ from or
# add to the roster owner. Only exceptions need an entry; everything else
# matches on the roster's `owner` field.
OWNER_ALIASES: Dict[str, List[str]] = {
    # Salik Mallick's office shows up under both spellings in the Order Log
    # (same as disconnects.run.RAF_OWNERS).
    "salik": ["Salik Mallick", "Salik Malik"],
}

# Order-Date pull window. We report a single target day but pull a few days so
# a Tableau refresh lag can't drop yesterday's orders entirely.
PULL_WINDOW_DAYS = 3

# Header-post dedup, per "day|channel" -> thread_ts (so a same-day re-run
# replies under the morning's header instead of opening a second one).
THREAD_STATE_PATH = CONFIG_DIR / "office_wrap_ups_threads.json"


def office_profiles(only: Optional[List[str]] = None) -> List[Dict[str, str]]:
    """[{key, owner, owner_aliases, channel_id, channel_name, slack_token_file}]
    resolved from office_metrics.OFFICES. `only` limits to those keys."""
    from automations.office_metrics import offices as OM
    off = OM.OFFICES
    keys = [k for k in OFFICE_KEYS if (only is None or k in only)]
    out: List[Dict[str, str]] = []
    for k in keys:
        v = off.get(k)
        if not v:
            continue
        owner = (getattr(v, "owner", "") or "").strip()
        out.append({
            "key": k,
            "owner": owner,
            "owner_aliases": OWNER_ALIASES.get(k, [owner]) if owner else
                             OWNER_ALIASES.get(k, []),
            "channel_id": getattr(v, "channel_id", "") or "",
            "channel_name": getattr(v, "channel_name", "") or k,
            "slack_token_file": getattr(v, "slack_token_file", "") or "",
        })
    return out


def yesterday(now: Optional[dt.datetime] = None) -> dt.date:
    return (now or dt.datetime.now()).date() - dt.timedelta(days=1)


def saved_thread_ts(day: dt.date, chan: str) -> Optional[str]:
    try:
        blob = json.loads(THREAD_STATE_PATH.read_text(encoding="utf-8"))
        return blob.get("%s|%s" % (day.isoformat(), chan)) or None
    except Exception:                                      # noqa: BLE001
        return None


def save_thread_ts(day: dt.date, chan: str, ts: str) -> None:
    try:
        try:
            blob = json.loads(THREAD_STATE_PATH.read_text(encoding="utf-8"))
        except Exception:                                  # noqa: BLE001
            blob = {}
        blob["%s|%s" % (day.isoformat(), chan)] = ts
        for k in sorted(blob)[:-60]:
            blob.pop(k, None)
        THREAD_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        THREAD_STATE_PATH.write_text(json.dumps(blob, indent=2),
                                     encoding="utf-8")
    except Exception:                                      # noqa: BLE001
        pass
