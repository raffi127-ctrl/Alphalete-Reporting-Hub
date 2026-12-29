"""Settings for the cancel/disconnect feedback outreach.

RingCentral creds live in their OWN file (cancel-feedback-rc-creds.json), a
SEPARATE credential from the wrap-up auto-read JWT: that one signs in as the
"HR Department" user (can read Dylan's line but can't send from his number),
while this one signs in as the "Dylan Twaddle" user (ext 108) that OWNS
214-845-6450, so sends go out same-extension. Don't merge the two.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Dict

CONFIG_DIR = Path.home() / ".config" / "recruiting-report"

# --- RingCentral (dedicated Dylan-user JWT; see module docstring) ------------
RC_BASE_URL = "https://platform.ringcentral.com"
RC_CREDS_PATH = CONFIG_DIR / "cancel-feedback-rc-creds.json"


def rc_creds() -> Dict[str, str]:
    """client_id/client_secret/jwt + send_from/send_extension_id/
    expected_owner_id, read from the dedicated creds file."""
    return json.loads(RC_CREDS_PATH.read_text(encoding="utf-8-sig"))


# --- Message -----------------------------------------------------------------
# Dylan's wording (2026-11-17). One template for both cancels and disconnects.
# No opt-out line by Dylan's choice; STOP is still auto-honored on the backend.
MESSAGE_TEMPLATE = (
    "Hi {first}, this is Dylan reaching out about the AT&T order you placed "
    "with the local Door to Door reps — we saw your internet order didn't "
    "end up going as planned. We'd really value your honest written feedback: "
    "what was the main reason it didn't work out for you? It genuinely helps "
    "us do better. Thanks for taking a second to reply - I'll pass this "
    "feedback along to the local office for coaching!"
)


def render(first: str) -> str:
    return MESSAGE_TEMPLATE.format(first=(first or "there").strip() or "there")


# --- Auto-explanation reply --------------------------------------------------
# When a customer writes back confused ("what do you mean it didn't go as
# planned?"), reply once explaining their account showed up on our end as
# cancelled / disconnected. The wording differs by kind:
#
#  CANCELLED (Dylan, 2026-12-17): point at the most common real cause — an order
#  cancels on AT&T's side when there's ALREADY existing AT&T service at the
#  address — and ask them to confirm that, so we learn why it fell through.
EXPLAIN_TEMPLATE_CANCEL = (
    "Hi {first}, sorry for the confusion — I just meant that the AT&T internet "
    "you set up with the local Door to Door reps showed up on our end as "
    "cancelled for some reason. If you initiated this, please share your "
    "feedback when you have a moment. If it cancelled and you weren't aware, "
    "usually the culprit is that there's already existing AT&T internet in some "
    "way at the address used on the order. Is there already existing service "
    "there?"
)

#  DISCONNECTED: a simpler acknowledgement + open-ended ask (no cancel-specific
#  "existing service" cause).
EXPLAIN_TEMPLATE_DISCONNECT = (
    "Hi {first}, sorry for the confusion — I just meant that your AT&T internet "
    "account showed up on our end as disconnected. If that's not right, or "
    "you'd like a hand getting it sorted out, just let me know and I'll point "
    "you in the right direction. And if you have a quick second, what was the "
    "main reason it didn't work out? It genuinely helps us do better. Thanks "
    "{first}!"
)


def _status_phrase(kind: str) -> str:
    """Map an Outreach Kind ('cancel', 'disconnect', 'cancel+disconnect', or
    blank) to the words used for the ledger's 'Status Explained' column."""
    kinds = {k for k in (kind or "").strip().split("+") if k}
    has_c, has_d = "cancel" in kinds, "disconnect" in kinds
    if has_c and has_d:
        return "cancelled and then disconnected"
    if has_d:
        return "disconnected"
    if has_c:
        return "cancelled"
    return "cancelled or disconnected"   # unknown kind: stay honest, don't guess


def render_explanation(kind: str, first: str) -> str:
    """Pick the template by kind. Anything with a cancel gets the cancel wording
    (the 'existing service' cause is the actionable one); disconnect-only gets
    the disconnect wording; an unknown/blank kind falls back to cancel."""
    name = (first or "there").strip() or "there"
    kinds = {k for k in (kind or "").strip().split("+") if k}
    if "disconnect" in kinds and "cancel" not in kinds:
        return EXPLAIN_TEMPLATE_DISCONNECT.format(first=name)
    return EXPLAIN_TEMPLATE_CANCEL.format(first=name)


# Only ever send one explanation to a given number, like the outreach ledger.
ONE_EXPLANATION_PER_CUSTOMER = True


# --- Compliance / sending guards ---------------------------------------------
# Only send during local daytime (TCPA quiet hours are 8am-9pm). Hours are the
# recipient-local clock; we approximate with the account's local time.
QUIET_HOURS = (8, 21)          # [start, end) in 24h local time
ONE_TEXT_PER_CUSTOMER = True   # never text the same number twice, ever
STOP_WORDS = {"stop", "stopall", "unsubscribe", "cancel", "end", "quit",
              "optout", "opt-out", "revoke"}

# --- Log (dedicated Google Sheet; Outreach + Responses tabs) -----------------
# Filled in once the sandbox sheet is created. Empty => no sheet wired yet, so
# live sends are refused and dry-run just prints what it WOULD log.
# Two tabs on Raf's all-in-one captainship sheet (same book the cancels +
# disconnects reports write to), so the automation already has write access and
# Dylan already views it — no new file, no scope/sharing problem (Dylan 2026-11-18).
LOG_SHEET_ID = "1Xddk29xvB3LYp24KndVbijgTngUVSAuQ-r5tjh7uqO8"
OUTREACH_TAB = "Cancel Feedback - Outreach"
RESPONSES_TAB = "Cancel Feedback - Responses"
OUTREACH_HEADERS = ["Texted At", "Customer", "Phone", "Kind", "Reason", "Rep",
                    "Owner", "Status", "Message ID"]
RESPONSES_HEADERS = ["Received At", "Phone", "Customer", "Feedback", "Opted Out",
                     "Message ID", "Owner", "Kind", "Rep"]
# Ledger of auto-explanation replies we've sent, so a customer is explained to
# at most once. "Reply Message ID" is the inbound reply that triggered it.
EXPLAIN_TAB = "Cancel Feedback - Explanations"
EXPLAIN_HEADERS = ["Sent At", "Phone", "Customer", "Status Explained",
                   "Trigger Reply", "Reply Message ID", "Message ID",
                   "Owner", "Kind", "Status"]

# --- Source window -----------------------------------------------------------
# Status Date == the target day (yesterday). The crosstab URL still pulls a wide
# Order-Date window so a status change on an older order is caught.
ORDER_WINDOW_DAYS = 40


def yesterday(now: dt.datetime | None = None) -> dt.date:
    return (now or dt.datetime.now()).date() - dt.timedelta(days=1)


# Office scope. Preview on Rafael Hidalgo's OWN office first (Dylan 2026-11-17),
# then roll out to his whole captainship. "full" = RAF_OWNERS (both source
# modules'); Starr/Sahil are a different captainship and are intentionally out.
TEST_OWNERS = {"Rafael Hidalgo"}


def captainship_owners() -> set:
    """Every office in Rafael Hidalgo's captainship (union of both source
    modules' RAF_OWNERS, in case one adds an office before the other)."""
    from automations.canceled_orders import run as cr
    from automations.disconnects import run as dr
    return set(cr.RAF_OWNERS) | set(dr.RAF_OWNERS)


def sahil_owners() -> set:
    """Sahil Multani's office (Wayne's captainship in Tableau). Its own scope so
    it can be previewed before it joins the daily send (Dylan 2026-12-17)."""
    from automations.canceled_orders import run as cr
    return set(cr.SAHIL_OWNER)


# Omar Mohamad's office (Kalkan Marketing, OwnerVille 24153) — promoted into
# Raf's captainship 2026-10-27 but not in the RAF_OWNERS rosters, which also
# drive Raf's daily cancels/disconnects posts. Kept here so adding him to the
# texts doesn't change those posts (Dylan 2026-12-18). Both spellings in use.
OMAR_OWNERS = {"Omar Mohamad", "Omar Mohammad"}

# Offices newly in Raf's captainship, same situation as Omar's: on the
# captainship boards but not in RAF_OWNERS (Dylan 2026-12-29). The Order Log
# filter ignores case, so one spelling each covers "McSpadden"/"Mcspadden".
NEW_OFFICE_OWNERS = {"Ryan Mcspadden", "Vincent Dodson", "Hasan Salame"}


def owners_for_scope(scope: str) -> set:
    """'test' => Rafael's office only; 'sahil' => Sahil Multani's office only;
    'omar' => Omar Mohamad's office only;
    'new-offices' => Ryan Mcspadden, Vincent Dodson and Hasan Salame only;
    'full' => the whole captainship; 'all' => captainship + Sahil + Omar + new offices
    (the daily live send; Sahil since 2026-12-17, Omar since 2026-12-18,
    Ryan / Vincent / Hasan since 2026-12-29)."""
    if scope == "test":
        return set(TEST_OWNERS)
    if scope == "sahil":
        return sahil_owners()
    if scope == "omar":
        return set(OMAR_OWNERS)
    if scope == "new-offices":
        return set(NEW_OFFICE_OWNERS)
    if scope == "all":
        return (captainship_owners() | sahil_owners() | OMAR_OWNERS
                | NEW_OFFICE_OWNERS)
    return captainship_owners()
