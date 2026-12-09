"""B2B track for the 2nd-round auditor (Raf, #lucy-projects 2026-12-09).

A few offices sell to BUSINESSES, not homes. Their reps get the SAME audit,
with the door-to-door pieces swapped for B2B ones:
  - Posture          — unchanged
  - D2D Framing      → B2B Framing (no "at the customer's home" required)
  - Pay Explanation  — same 7 checks, B2B law of averages instead of 30 → 10 → 1-2
  - Schedule         → the B2B hours

Nobody clicks anything: the bot already knows each rep's owner (reps.json, set
when the rep answers "who's your owner?"). A rep under an owner in B2B_OWNERS
is graded B2B; everyone else D2D, exactly as before. A NEW rep (owner not
answered yet) is graded on whichever one the recording shows.

ON since 2026-12-09 (all three blanks filled in by Raf). Set any to None to turn it off. While any is None every rep is
graded D2D and the prompt is byte-for-byte what it was. Law of averages +
hours + framing words: Raf, 2026-12-09.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# ── Fill these in, then deploy b2b.py ─────────────────────────────────────────

# Owners whose reps get the B2B audit. Matched against the owner's name (or an
# alias) on the bot's own owner list, by first name or full name, any case.
# Raf 12/9: "We really only have Evelise, Roshan, and McSpadden's about to
# promote Max." Max isn't an owner on the bot yet — until he is, his reps
# answer "McSpadden" and stay D2D (McSpadden himself is D2D — Megan 12/9).
# Valeria TRISTAN (Altura Marketing, B2B) added at Eveliz's ask 12/9 — full
# name on purpose: Valeria Rodea and Valeria Zavala are not B2B.
B2B_OWNERS: tuple[str, ...] = ("Eveliz", "Roshan", "Max", "Valeria Tristan")

# The B2B version of "30 customers a day, 10 good conversations, 1-2 signups".
# Raf 12/9: "Same law of averages." Same numbers, said about businesses.
B2B_LAW_OF_AVERAGES: str | None = (
    "30 conversations a day, 10 good conversations, 1-2 signups a day")

# The B2B version of "Mon-Fri ~11am-8:30pm + Sat 9am-4pm".
# Raf 12/9: "Monday through Friday, 8 am to 6 pm, Saturday, 9 to 5 pm."
B2B_SCHEDULE: str | None = "Monday-Friday 8am-6pm + Saturday 9am-5pm"

# Words that earn credit for B2B framing — what replaces "at the customer's
# home". Raf 12/9 said yes to: "we meet the business owner face-to-face at
# their business" + "warm leads". Eveliz 12/9: "we go directly to the business
# to speak with the business owner".
B2B_FRAMING: tuple[str, ...] | None = (
    "we go directly to the business to speak with the business owner",
    "we meet the business owner face-to-face at their business",
    "face-to-face with the business owner",
    "at their business / at their place of business",
    "warm leads",
)

# ──────────────────────────────────────────────────────────────────────────────


def ready() -> bool:
    """True once every blank is filled. Until then nobody is graded B2B."""
    return bool(B2B_OWNERS and B2B_LAW_OF_AVERAGES and B2B_SCHEDULE and B2B_FRAMING)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (s or "").lower())).strip()


def is_b2b_owner(owner: dict | None) -> bool:
    """Owner record from owners.json → is it a B2B office? A B2B_OWNERS entry
    matches the owner's full name, or its first word ("Eveliz" → "Eveliz
    Wright"), or any saved alias. Whole words only: "Max" never hits "Maxwell"."""
    if not owner:
        return False
    names = [owner.get("name", "")] + list(owner.get("aliases") or [])
    have = set()
    for n in map(_norm, names):
        if n:
            have.add(n)
            have.add(n.split()[0])
    return any(_norm(w) in have for w in B2B_OWNERS)


def owner_for(audio_path: Path, runtime_dir: Path) -> dict | None:
    """The owner of the rep who sent this recording, or None (not a Slack
    upload, or a new rep who hasn't answered the owner question yet).
    slack_pending.json (sender) → reps.json (owner_id) → owners.json."""
    parts = audio_path.name.split("_")
    if not audio_path.name.startswith("slack-") or len(parts) < 2:
        return None
    key = f"{parts[0]}_{parts[1]}"
    try:
        pending = json.loads((runtime_dir / "slack_pending.json").read_text(encoding="utf-8"))
        uid = (pending.get(key) or {}).get("user")
        reps = json.loads((runtime_dir / "reps.json").read_text(encoding="utf-8")).get("reps", {})
        owner_id = (reps.get(uid) or {}).get("owner_id") if uid else None
        if not owner_id:
            return None
        owners = json.loads((runtime_dir / "owners.json").read_text(encoding="utf-8")).get("owners", [])
    except Exception:  # noqa: BLE001 — no roster = D2D, never a failed audit
        return None
    return next((o for o in owners if o.get("id") == owner_id), None)


def track_for(audio_path: Path, runtime_dir: Path) -> str:
    """'b2b', 'd2d', or 'unknown' (owner not on file yet → Lucy decides from
    the recording, so a new rep's FIRST audit is already the right campaign —
    Megan 12/9). Always 'd2d' while B2B isn't ready.

    Why not wait for the owner: the bot asks "who's your owner?" only AFTER
    the audit is graded (slack_watcher.post_completion_to_slack), so the owner
    can't decide a new rep's first audit. A B2B pitch says "business owner"
    all through it (Eveliz 12/9), so the recording tells."""
    if not ready():
        return "d2d"
    owner = owner_for(audio_path, runtime_dir)
    if owner is None:
        return "unknown"
    return "b2b" if is_b2b_owner(owner) else "d2d"


_HEAD_KNOWN = """

# 🏢 THIS IS A B2B INTERVIEW — THESE RULES REPLACE THE DOOR-TO-DOOR ONES
This rep's office sells to BUSINESSES (B2B), not to people at home. Grade
everything exactly as the framework above says, EXCEPT the parts below. Where
this section disagrees with anything above (including any grading notes),
THIS SECTION WINS.
"""

_HEAD_DECIDE = """

# 🏢 B2B OR D2D? DECIDE FROM THE RECORDING FIRST
This rep's office isn't on file yet, so decide from the recording which kind
of interview this is BEFORE you grade:
- B2B: the rep describes the job as going to BUSINESSES — going directly to
  the business, talking to the business owner.
- D2D: the rep describes meeting customers at their HOMES, or never describes
  the customers as businesses.
If it is B2B: grade with the B2B rules below. Where they disagree with
anything above (including any grading notes), the B2B rules WIN.
If it is D2D: IGNORE everything from here down and grade exactly as the
framework above says (the score header stays "D2D Framing").

# B2B RULES (only for a B2B interview)
"""

_RULES = """
## Posture Score (X/5) — unchanged. Grade it exactly as above.

## B2B Framing Score (X/5) — replaces the "D2D Framing Score"
How well the rep describes the face-to-face, in-person-with-businesses nature
of the work WITHOUT saying "door-to-door" or "d2d".

The rep should hit BOTH:
(a) In Frame 5 (Stage 1 / Entry Level): explains how we get the leads and
    that we meet business owners face-to-face. Any of these earns full credit
    (treat them as interchangeable):
{framing}
(b) In Frame 9 (Compensation, customer example): gives the law of averages
    — {law} — said about businesses / business owners.

Saying "business", "business owner", "their business", "at the business" or
"small businesses" is CORRECT for this rep. NEVER flag it, mark it ⚠️/❌, or
dock points for it anywhere in the report (Eveliz 2026-12-09: before this
section existed, every "business owner" got flagged).

NEVER dock a B2B rep for not saying "at the customer's home", "at their place
of residence", or any other home/comfort wording — B2B customers are
businesses. Wherever the framework above asks for the "30 → 10 → 1-2 ...
face-to-face at the customer's home" math (D2D Framing AND Pay Explanation),
for this rep it is the law of averages above with NO home wording required.

Scoring: the same 0-5 scale as the D2D Framing score above, reading "positive
B2B framing" wherever it says "home/comfort framing".

## Pay Explanation Score (X/7) — the same 7 checks, with two changes
- The customer example can be a business customer. Don't require the
  family-plan / iPhone example.
- The law-of-averages math is credited without any "at their home" wording.

## Frame 10 — Schedule
The B2B schedule is: {schedule}
Anything close to that is a hit. The D2D "Monday-Friday 11am-8:30pm +
Saturday 9am-4pm" times do NOT apply to this rep. If the questionnaire's
days/hours questions (Q3, Q4) use the B2B days/hours, that is full credit.

## Overall score
The "-1 for saying door-to-door without home/comfort replacement" penalty
becomes: -1 for saying "door-to-door" or "d2d" without positive B2B framing.

## Report format for this rep
- Second score table header is exactly:
  | Posture | B2B Framing | Pay Explanation | Overall |
  (same order, same X/5 | X/5 | X/7 | X/10 values).
- Title the breakdown section "## B2B Framing breakdown (X/5)", with (a) and
  (b) as above, plus any "door-to-door" / "d2d" mentions (timestamp + quote).
- In "Posture & Tonality violations", list "Said door-to-door without
  positive B2B framing" instead of the home/comfort line.
"""


def rules(decide_from_audio: bool = False) -> str:
    """The B2B block appended to the grading instructions. '' until ready().
    decide_from_audio: owner unknown → Gemini picks B2B vs D2D from the
    recording, then uses these rules only if it's B2B."""
    if not ready():
        return ""
    framing = "\n".join(f'    - "{p}"' for p in B2B_FRAMING or ())
    body = _RULES.format(framing=framing, law=B2B_LAW_OF_AVERAGES,
                         schedule=B2B_SCHEDULE)
    return (_HEAD_DECIDE if decide_from_audio else _HEAD_KNOWN) + body


def graded_b2b(report_md: str) -> bool:
    """Did this report come out on the B2B track? (its score header says so)"""
    return "b2b framing" in (report_md or "").lower()
