"""Classify an inbound reply: is the customer asking what we *mean* (confused
about why we reached out), as opposed to giving actual feedback?

Only a confusion question triggers the auto-explanation. This is deliberately
conservative: the outreach text itself says "didn't end up going as planned,"
so a genuine feedback reply often repeats that phrase ("yeah it didn't go as
planned, nobody showed up"). We must NOT treat that as confusion. We match only
when the customer is clearly *asking* — "what do you mean", "I didn't cancel",
"I still have service", etc. — never on the bare "didn't go as planned" phrase.

Pure + offline, so it is unit-tested without RingCentral.
"""
from __future__ import annotations

import re

# Each pattern signals the customer doesn't understand WHY we texted — they're
# questioning it, not answering it. Matched case-insensitively anywhere in the
# reply. Keep these tight: add a phrase only if it reads as a question/denial,
# not as a reason someone would give for cancelling.
_CONFUSED_PATTERNS = [
    r"what do(es)? (you|u|that|this) mean",
    r"what('?s| is| does that)? ?mean",
    r"what are (you|u) (talking|referring) about",
    r"what happened",
    r"what('?s| is) going on",
    r"what order",
    r"what('?s| is) this (about|regarding|for)",
    r"i (don'?t|do not|dont) (understand|get it|follow)",
    r"(i'?m|im|i am|so) confused",
    r"\bconfused\b",
    r"(i|we) (didn'?t|did not|never) cancel",
    r"(i|we) (didn'?t|did not|never) disconnect",
    r"(i|we) (didn'?t|did not|never) (order|sign up|request)",
    r"(i|we) still have (service|internet|wifi|it)",
    r"(my |our )?(service|internet|wifi) (is )?(still )?(fine|working|active|on|good)",
    r"(everything|it'?s|its|it is) (still )?(fine|working|good|active)",
    r"(i|we) have (service|internet|wifi)",
    r"nothing('?s| is) wrong",
    r"who (is|are) (this|you)",
    r"who('?s| is) this",
    r"\bhuh\b",
    r"\bwdym\b",
]
_CONFUSED_RE = re.compile(
    "|".join("(?:%s)" % p for p in _CONFUSED_PATTERNS), re.IGNORECASE)

# A customer who has given us an actual REASON (why it cancelled / didn't work
# out) has already explained — do NOT send the explanation, even if the same
# message also contains a confused-sounding phrase ("nobody showed up, what do
# you mean?"). These catch the common cancellation reasons + competitor switches.
# Biased toward catching a reason: the team would rather stay quiet than ask
# someone to explain something they've already explained.
_REASON_PATTERNS = [
    r"\bbecause\b",
    r"too (expensive|much|high|pricey|costly|slow)",
    r"(can'?t|cannot|couldn'?t|can not) afford",
    r"(price|pricing|cost|costs|bill|billing|rate|charge|charged|expensive|cheaper)",
    r"found (a )?(better|cheaper)",
    r"better (deal|offer|price|rate|plan)",
    r"(switch|switched|switching|stay|staying|went|going) (to|with|back)",
    r"(spectrum|xfinity|comcast|verizon|t-?mobile|at&?t u-?verse|frontier|\bcox\b|"
    r"optimum|starlink|metro|cricket|boost)",
    r"chang(ed|e|ing) my mind",
    r"(decided|chose|choosing) (not|to|against)",
    r"no longer (want|need|interested|needed)",
    r"(don'?t|do not|didn'?t|did not|no longer) (want|need)",
    r"(moved|moving|relocat|relocating)",
    r"(installer|tech|technician|they|he|nobody|no one|noone) "
    r"(never |didn'?t |did not )?(show|showed|came|come|install|installed)",
    r"never (showed|came|installed|got installed|worked)",
    r"(no one|nobody|noone) (ever )?(showed|came|installed)",
    r"slow (speed|speeds|internet|service|connection|wifi)",
    r"not (interested|happy|satisfied|working out)",
    r"(bad|poor|terrible|horrible|awful) (service|experience|signal|connection|speed)",
    r"(already (cancel|cancelled|switched|have another))",
]
_REASON_RE = re.compile(
    "|".join("(?:%s)" % p for p in _REASON_PATTERNS), re.IGNORECASE)


def looks_confused(text: str) -> bool:
    """True if the reply reads as the customer asking what we mean / denying the
    cancel or disconnect, rather than giving a reason it didn't work out."""
    t = (text or "").strip()
    if not t:
        return False
    return bool(_CONFUSED_RE.search(t))


def gives_reason(text: str) -> bool:
    """True if the reply contains an actual reason / explanation for the cancel
    or disconnect (price, a competitor switch, a no-show install, 'changed my
    mind', etc.). A message that gives a reason is feedback, not confusion."""
    t = (text or "").strip()
    if not t:
        return False
    return bool(_REASON_RE.search(t))


def should_explain(text: str) -> bool:
    """Send the explanation only for a GENUINELY confused reply: it reads as
    confusion AND gives no reason of its own."""
    return looks_confused(text) and not gives_reason(text)
