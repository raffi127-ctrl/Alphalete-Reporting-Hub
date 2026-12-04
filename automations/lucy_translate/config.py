"""Wiring for Lucy Translate — someone posts in an ARS team channel, Lucy
replies in that post's thread with it in English.

Ask (Megan, 2026-12-02): "when someone posts in this channel I want lucy to
respond in a reply with it translated to english" — for #ars-team-announcements,
then "same for this one" for #ars-team-random.

No secrets here: Slack = the shared Lucy token (slack_metrics_post._client),
Claude = brand_audit.credentials.anthropic_api_key() (keys.json on the box).
"""
from __future__ import annotations

# --- 1) The channels Lucy watches ---------------------------------------------
# Channel ID -> name (the name is only for logs). Lucy Reporting must be a
# MEMBER of each (both are private). To add a channel: invite Lucy Reporting,
# then add a line here. Its existing posts are skipped the first time (BASELINE).
CHANNELS: dict[str, str] = {
    "C0CL2S54PH9": "ars-team-announcements",   # Camila, 2026-11-23
    "C0CNRMYQE6A": "ars-team-random",          # Camila, 2026-12-02
}

# --- 2) Who posts the translation ---------------------------------------------
# A live run refuses to post unless this machine's Slack token IS Lucy
# Reporting (resources/owner-slack-ids.md). On Megan's laptop the same code
# would otherwise post the translations under HER name.
LUCY_USER_ID = "U0BCG8F9B5Z"

# --- 3) What the reply looks like ---------------------------------------------
# First line of every translation reply. Also how Lucy recognises her own
# reply in a thread (so a lost state file never makes her post twice) — change
# it and old threads stop being recognised.
REPLY_HEADER = ":flag-us: *In English:*"

# --- Argentine slang ----------------------------------------------------------
# Words Claude tends to translate literally with the wrong tone. Each one is
# sent to Claude as "word -> how to say it in English". To add one: a new line,
# lowercase. (Eve 12/4: "qué cancher" came out as "cocky", which sounds negative.)
SLANG: dict[str, str] = {
    "qué cancheer / qué cancher / cancher / canchero (any number of e's)": "cool! / so cool! (praise, never 'cocky')",
}

# --- What Lucy leaves alone ---------------------------------------------------
# A post that is ONE of these words and nothing else (tags, emoji and
# punctuation don't count) gets no reply — Megan 2026-12-02: "skip one-word
# greetings like hola". Stretched spellings count too: "Holaaaa @Eve!!",
# "buenasss", "CHAU :wave:". Two words or more ("hola a todos") still get
# translated. Write each word lowercase, no accents, no doubled letters.
SKIP_GREETINGS = frozenset({
    "hola", "holi", "holis", "holu", "ola",
    "buenas", "chau", "chao", "adios", "saludos",
})

# --- Timing -------------------------------------------------------------------
# Wait this long after a post before translating, so a quick typo fix lands
# first. Later edits are still caught: the reply is updated in place.
SETTLE_SECONDS = 30

# Posts older than this are never translated (e.g. the box was off for a day).
MAX_POST_AGE_HOURS = 12

# An edited post gets its translation re-done for this long after it was posted.
EDIT_WINDOW_HOURS = 24

# How many recent top-level messages to read per channel each run.
SCAN_LIMIT = 30

# A post whose translation keeps failing (Claude down, etc.) is retried every
# run up to this many times, then left alone (logged, never a channel post).
MAX_ATTEMPTS = 10

# --- Claude -------------------------------------------------------------------
MODEL = "claude-opus-5-5"
EFFORT = "low"          # plain translation — no deep reasoning needed
