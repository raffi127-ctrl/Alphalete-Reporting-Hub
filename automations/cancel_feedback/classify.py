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

# Two ways a customer can need the explanation (Dylan 2026-12-29: "only send if
# they legitimately don't know what happened or are asking for an explanation").
# Matched case-insensitively anywhere in the reply. Merely HAVING service, or
# having BEEN confused by a rep, is not on either list.
#
# 1. ASKING us, right now, what the text is about.
_ASKING_PATTERNS = [
    r"what (do|does|did) (you|u|that|this|it) mean",
    r"(not sure|don'?t know|do not know|unsure) what (you|u|this|that|the issue)",
    r"what('?s| is) (that|this|it) mean",
    r"what (are|r) (you|u) (talking|referring) (about|to)",
    r"(^|[.!?,]\s*)what happened\s*(\?|$|to (my|the|our))",
    r"(don'?t|do not|didn'?t) know (what|why|that it|it was|it got)",
    r"what('?s| is) (going on|happening|the (issue|problem))",
    r"(what|which) order\b[^.!]*(\?|$)",
    r"what('?s| is) this (about|regarding|for|in reference)",
    r"(i|we) (don'?t|do not) (understand|get it|follow)",
    r"(^|[^a-z])(i'?m|im|i am|we'?re|we are) (so |very |a little |a bit |really |still |mostly |just )*confused",
    r"^\W*(confused|huh|wdym)\W*$",
    r"\bwdym\b",
    r"(^|[.!?]\s*)huh\s*\?",
    r"(can|could|would) (you|u) (please )?(explain|elaborate|clarify)",
    r"(explain|clarify) (this |that |it )?(to me|please)|please (explain|clarify|elaborate)",
    r"(how|why) (did|was|is|has) (it|my|our|the)[^.!]*(cancel|disconnect|go as planned|gone as planned)",
    r"(is|was) (it|this|that|my order|the order) cancell?ed\s*\?",
    r"is there (an? )?(issue|problem)[^.!]*\?",
    r"(is|was) (something|anything) wrong[^.!]*\?",
    r"who (is|are) (this|you)|who('?s| is) this",
]
# 2. NOT AWARE: they say they never cancelled / disconnected / ordered.
_UNAWARE_PATTERNS = [
    r"(i|we) (didn'?t|did not|never|haven'?t|have not) (cancel|disconnect)",
    r"(i|we) (didn'?t|did not|never) (order|sign up|request)",
    r"(wasn'?t|was not|not|weren'?t) aware[^.!]*(cancel|disconnect)",
    r"(as far as|far as) (i|we) know",
]
_ASKING_RE = re.compile("|".join("(?:%s)" % p for p in _ASKING_PATTERNS),
                        re.IGNORECASE)
_UNAWARE_RE = re.compile("|".join("(?:%s)" % p for p in _UNAWARE_PATTERNS),
                         re.IGNORECASE)

# The customer says it is sorted out ("they explained it, so now I'm good"), or
# that they cancelled it themselves. Nothing left to explain.
_RESOLVED_PATTERNS = [
    r"(i'?m|im|i am|we'?re|we are|it'?s|its|everything('?s| is)?|now) (now )?(all )?"
    r"(good|set|fine|ok|okay|squared away)( now)?\b(?! (deal|price|service|for nothing))",
    r"\ball (good|set|sorted|fixed|taken care of)\b",
    r"(got|been|is|was|were|are) (it |that |this |all )*(resolved|fixed|sorted|straightened|"
    r"figured out|taken care of|reprocessed)",
    r"(should be|being|getting) (reprocessed|fixed|resolved)",
    r"(figured|sorted|straightened|worked) (it|that|everything) out",
    r"no (worries|problem|issues)\b",
    r"(^|[^a-z])(i|we) (already |just )?(cancell?ed|disconnected)\b",
    r"(i|we) (called?|had) to cancel",
]
_RESOLVED_RE = re.compile("|".join("(?:%s)" % p for p in _RESOLVED_PATTERNS),
                          re.IGNORECASE)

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
    r"\b(prices?|pricing|costs?|bills?|billing|rates?|charged?|expensive|cheaper)\b",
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
    r"(not|n'?t) qualify|found out why",
    r"(already (cancel|cancelled|switched|have another))",
]
_REASON_RE = re.compile(
    "|".join("(?:%s)" % p for p in _REASON_PATTERNS), re.IGNORECASE)


def _clean(text: str) -> str:
    # Phones send curly apostrophes; the patterns are written with straight ones.
    return (text or "").replace("\u2019", "'").replace("\u2018", "'").strip()


def is_resolved(text: str) -> bool:
    """True if the reply says it is sorted out, or that they cancelled it
    themselves, and doesn't also ask us something."""
    t = _clean(text)
    return bool(_RESOLVED_RE.search(t)) and not _ASKING_RE.search(t)


def looks_confused(text: str) -> bool:
    """True only if the reply asks us to explain, or shows the customer doesn't
    know their order was cancelled / disconnected."""
    t = _clean(text)
    if _ASKING_RE.search(t):
        return True
    return bool(_UNAWARE_RE.search(t)) and not _RESOLVED_RE.search(t)


def gives_reason(text: str) -> bool:
    """True if the reply contains an actual reason / explanation for the cancel
    or disconnect (price, a competitor switch, a no-show install, 'changed my
    mind', etc.). A message that gives a reason is feedback, not confusion."""
    t = _clean(text)
    if not t:
        return False
    return bool(_REASON_RE.search(t))


def should_explain(text: str) -> bool:
    """Send the explanation only for a GENUINELY confused reply: it reads as
    confusion AND gives no reason of its own."""
    return looks_confused(text) and not gives_reason(text)
