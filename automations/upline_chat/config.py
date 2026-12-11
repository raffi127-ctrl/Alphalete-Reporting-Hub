"""Who goes in every upline chat, and what Lucy says there.

RAF'S ASK (Loom, 2026-12-05): every Tuesday the office does week-one combos and
opens an iMessage group per new start -- "the upline chat" -- with the people
who are upline to every rep in the office. Doing it by hand (search the name,
add, rename) is slow. Lucy does it at NOON TUESDAY (Megan, 2026-12-05), for
every new start the sales board marks Here on Tuesday, adds their TRAINER
(Megan: "you'd just need to add the actual trainer"), names it
"<First name> Upline Chat" (the name Raf already uses: "Macie Upline Chat"),
and then leaves (Raf: "Lucy can remove herself right afterwards").

NUMBERS NEVER LIVE HERE -- the repo is PUBLIC. The six upline numbers sit in a
machine-local file, PHONES_PATH, shipped to Lucy 1 with
    mc.enqueue("set_cred_file", "upline-chat-phones <json>", machine="Lucy 1")
Only the NAMES are in this file.
"""
from __future__ import annotations

from pathlib import Path

# Lucy 1 is the fleet's iMessage box (alphaletereporting@): the "Alphalete
# Group Text" Shortcut that opens new groups is built there, and Lucy 3's
# iMessages reach some phones and not others
# [[reference_lucy3_imessage_partial_delivery]].
MACHINE = "Lucy 1"

_CONFIG_DIR = Path.home() / ".config" / "recruiting-report"
PHONES_PATH = _CONFIG_DIR / "upline-chat-phones.json"
STATE_PATH = _CONFIG_DIR / "upline-chats-made.json"

# THE UPLINES, in the order Raf named them. Label -> every way the sales
# board's Trainers column may spell them, so a trainer who IS an upline (the
# board says "Bas", "AL") is not added twice. "Beth" in the Loom's transcript
# is Bas (Megan, 2026-12-05); "Allison, who does the attendance" is Alisson
# Rodriguez; "Tiffany, who does lineup territory" is Tiffani Brown.
UPLINES = (
    ("Raf", ("raf", "rafael", "rafael hidalgo", "raf hidalgo")),
    ("Bas", ("bas", "bass", "bas elhassan", "bas el hassan",
             "basil elhassan", "basil el hassan")),
    ("JD", ("jd", "jd mascorro", "josh mascorro")),
    ("Al", ("al", "al kennel", "algemar kennel", "aglemar kennel", "algemar",
            "aglemar")),
    ("Alisson", ("alisson", "allison", "alisson rodriguez",
                 "allison rodriguez")),
    ("Tiffani", ("tiffani", "tiff", "tiffany", "tiffani brown",
                 "tiffany brown")),
)

# TUESDAY'S ROLL CALL. Raf: "if it says here for Tuesday". "Here" on the
# sales board is the two GREEN statuses, Here and Hwk1C (here + week-one
# combo), AND Late (yellow) -- Megan 2026-12-05: "Late (yellow) will also
# count as here". Off, O-NA, NoShow, CR (classroom, a Tuesday start) and
# T/Terminated get no chat. Exact folded values, so nothing new slips in
# unnoticed: any other word is listed in the run as skipped, by name.
HERE_MARKS = {"here", "hwk1c", "late"}
TUESDAY = 1   # weekday offset in the box, Mon = 0

CHAT_NAME = "{first} Upline Chat"

# The first message is what OPENS the group (Shortcuts' Send Message is the
# only scriptable multi-recipient send on macOS -- pair_chat.py explains why).
# Wording: Megan 2026-12-09 ("fix grammar flow and show me" -> "yes, switch it").
WELCOME = ("Welcome to the team, {first}! 🎉 This is your upline chat. Everyone "
           "in here is here to personally help you, so reach out anytime!")

# Megan: "if we're not 100% on the trainer's number then that should be sent
# in the group so they can add the correct person". Wording 2026-12-09.
TRAINER_UNSURE = ("Your leader, {trainer}, isn't in this chat yet. Support team, "
                  "can you please add them? 🙂")
TRAINER_BLANK = ("Your leader isn't in this chat yet. Support team, can you "
                 "please add them? 🙂")

# --------------------------------------------------------------------------
# WEDNESDAY (Raf, Slack 2026-12-11; Eve: "armalo así")
# --------------------------------------------------------------------------
# Tuesday Lucy makes the chat and STAYS in it (the Tuesday entry runs with
# --no-leave). Wednesday morning, once the board has the trainer, she:
#   1. adds the trainer, their upline and the team leader to the chat
#      (Raf: "add the upline as well as the upline team leader"; ADD_TRAINER),
#   2. names the new start's leaders off the mind map (leaders.py),
#   3. leaves.
WEDNESDAY = 2   # weekday, Mon = 0

LEADERS_MSG = ("{first}, meet your leaders! 🙌\n{lines}\n"
               "They've got you -- lean on them anytime!")

# Adding a member is a click in Messages' details panel, first run on Lucy 1
# Wednesday 2026-12-16 (Eve 12/11: "prendelo"). It can't make Wednesday worse:
# when the add doesn't take, the leaders message still goes out with the ask
# for the support team to add the trainer, and Lucy still leaves -- exactly
# what happens with this off.
ADD_TRAINER = True

# Anyone Lucy couldn't add (no sure number, or the click didn't take).
ADD_ASK = "Support team, can you please add {names} to this chat? 🙂"
ADD_LABELS = ("add member", "add members", "add people", "add contact")
