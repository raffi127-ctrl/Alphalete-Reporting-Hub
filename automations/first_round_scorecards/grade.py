"""Grade one 1st round transcript against the 13-item scorecard.

The scorecard is the one Rafael signed off on in the manual pilot (Sep 22-24):
5 red flags that should NOT happen + 6 must-dos that should, plus 2 more red
flags: calling it an office job, and saying it's fine to cancel or reschedule
(Megan, 2026-12-09). Every answer is
strictly YES / NO -- partly done counts as NOT done (Rafael, 2026-09-22).
Score = % of the 13 items passed, minus half an item for every script
portion said in the wrong words ("incorrect verbiage", Rafael 2026-09-30).
An office whose script leaves something for the 2nd round (pay, schedule,
commute) isn't counted on it: % of the items that apply (FORMATS).
90+ green, 70-89 yellow, under 70 red.

The model only answers the questions; the score is counted here, so it can
never drift from the rule above.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List

from automations.first_round_scorecards import office_facts

MODEL = "claude-opus-5-5"

# (key, question, kind). kind "red" = YES is bad; "must" = YES is good.
ITEMS = [
    ("retail", "Did she say the job is inside a retail store?", "red"),
    ("office_job", "Did she call it an office job?", "red"),
    ("base_pay", "Did she offer base pay / salary for the ENTRY-LEVEL role?", "red"),
    ("nine_to_five", "Did she say the schedule is 9-5?", "red"),
    ("mon_fri", "Did she say Monday-Friday only?", "red"),
    ("off_script_pay", "Did she quote pay different from the script?", "red"),
    ("cancel_ok", "Did she say it is fine to cancel or reschedule?", "red"),
    ("pushed_to_2nd", "Did she push anything to the 2nd interview instead of answering it?", "red"),
    ("management", "Did she talk about the management training program?", "must"),
    ("commute", "Did she check the EVERYDAY commute?", "must"),
    ("schedule", "Did she cover the schedule (full time, in person, day shifts, 40 hrs, Saturdays)?", "must"),
    ("wrap_up", "Did she do the wrap-up script?", "must"),
    ("check_ins", "Did she ask the check-in questions?", "must"),
    ("pay", "Did she explain the pay?", "must"),
]
SHORT = {                      # how a missed item reads in the Slack post
    "retail": "said it's in a retail store",
    "office_job": "called it an office job",
    "base_pay": "offered base pay for entry level",
    "nine_to_five": "said 9-5",
    "mon_fri": "said Monday-Friday only",
    "off_script_pay": "pay different from the script",
    "cancel_ok": "said it's fine to cancel or reschedule",
    "pushed_to_2nd": "pushed something to the 2nd interview",
    "management": "management training program",
    "commute": "everyday commute",
    "schedule": "schedule section",
    "wrap_up": "wrap-up script",
    "check_ins": "check-in questions",
    "pay": "explaining the pay",
}
# Items added after grades already went out. A result graded before one
# existed has no answer for it: it isn't counted, so an old score stays put.
#   office_job -- Megan 2026-12-09: saying it's an office job got more people
#   to the 2nd round but no more hires (output/1st-round-grade-vs-show-2026-12-05).
#   cancel_ok -- Megan 2026-12-09: the interviewers with fewer hires leave the
#   next step loose ("it's fine to cancel or reschedule").
#   pushed_to_2nd -- Megan 2026-12-09: "if anyone tries pushing anything to the
#   2nd interview -- we should be able to answer all the questions".
ADDED = {"office_job", "cancel_ok", "pushed_to_2nd"}

# Camila, 2026-12-29: "Lucy is flagging that the team is saying it's an 'in
# office position' when they are answering if this is retail or remote with a
# 'you have to come to the office every day'". Coming to the office every day is
# true and the right answer to that question; only calling the WORK office work
# is the flag. Same rule on both scripts.
_OFFICE_JOB = (
    "YES if she described the JOB itself as office work: called it an office job, an office or "
    "in-office position or an office environment; said the work is done mostly or all in the "
    "office, at a desk, or is admin or front desk work; or agreed when an applicant asked if "
    "it's an office job. NO if she only said they come to the office every day, that the "
    "position or the place they'd work is at the office, that the day starts there, or where "
    "the office is. That is true, and it's a right answer to \"is it remote, hybrid, retail or "
    "a call center?\", \"where would I be working?\" or the commute question (\"it's not "
    "remote, we're always here in the office\", \"we're not a store, you would come to the "
    "office every day\" = NO). Also NO: the 2nd interview, training or morning meeting being at "
    "the office, and work that is face to face or out in the field. If it could be read either "
    "way = NO.")

# Each office has its own script (Camila, 2026-10-06: Slack folder "1st ROUNDS
# SCRIPT" in every office channel; PDFs + text in output/1st-round-scripts/).
# Intro, company, management, commute and wrap-up are word for word the same
# in all of them -- only the PAY numbers and the SCHEDULE line change. So an
# office is just those few lines; everything else is shared. An owner with
# no script of their own is graded on Rafael's (the one used since 9/22).
#   mon_fri_ok: the script itself says Monday-Friday with no Saturdays, so
#               saying it is NOT the "Monday-Friday only" red flag.
_STD_40 = ("All the positions we are looking to fill in are FULL TIME, IN PERSON, DAY "
           "SHIFTS. We are talking about a minimum of 40 hours a week, with the "
           "possibility of working on Saturdays to make more bonuses.")
_STD_PAY = {"entry": "$900 - $1200", "assistant": "65k - 75k",
            "executive": "between $110k - $150k plus bonuses and commission and the "
                         "profits from the team", "executive_short": "$110-150k",
            # 2026-12-16: these offices' PDFs go from the pay straight to the
            # schedule -- no "is this a comfortable compensation rate?"
            "pay_check_in": False}
DEFAULT = {"entry": "$1000 - $1500", "assistant": "65k - 80k",
           "executive": "$250k plus bonuses and commission plus the profits from the revenue",
           "executive_short": "$250k", "schedule": _STD_40,
           "schedule_check": "Is that alright with you?", "mon_fri_ok": False,
           "pay_check_in": True}
OFFICES = {
    "Rafael Hidalgo": {},
    "Atef Choudhury": dict(_STD_PAY),
    "Aya Al-Khafaji": dict(_STD_PAY),
    "Cyrus Wade": dict(_STD_PAY),
    "Jamis Garay": dict(_STD_PAY),
    "Kash Rai": dict(_STD_PAY),
    "Khalil Mansour": dict(_STD_PAY),
    "Max Aden": dict(_STD_PAY),
    "Isaiah Revelle": dict(_STD_PAY, schedule=(
        "All the positions we are looking to fill in are FULL TIME, IN PERSON, DAY "
        "SHIFTS. We are talking about an 11am to 8pm schedule with the possibility of "
        "working on Saturdays 9 to 4 to make more bonuses.")),
    "Haytham Nagi": dict(_STD_PAY, schedule_check="Would that schedule work for you?",
                         schedule="The schedule is Monday through Friday, from 10:30AM "
                                  "to 8:30PM, Saturdays 10:00AM to 7:00PM."),
    "Jacob Dover": dict(_STD_PAY, schedule_check="Would that schedule work for you?",
                        schedule="The schedule is Monday through Friday, from 9:00AM to "
                                 "8:00PM, Saturdays 9:00AM to 7:00PM."),
    "Rashad Reed": dict(_STD_PAY, schedule_check="Would that schedule work for you?",
                        schedule="The schedule is Monday through Friday, from 11:00 AM "
                                 "to 8:30 PM and Saturdays 9:00 AM to 4:00 PM."),
    "Nii Teiko": dict(_STD_PAY, schedule_check="Would that schedule work for you?",
                      mon_fri_ok=True,
                      schedule="The schedule is Monday through Friday, from 10:30 to 8pm. "
                               "All of the positions we're currently hiring for are FULL "
                               "TIME, IN PERSON, DAY SHIFTS, with a minimum of 40 hours "
                               "per week."),
    # 2026-10-07: the offices Eve wasn't in the channel of (Camila added her)
    "Blue Mendoza": dict(_STD_PAY),
    "Christopher Williams": dict(_STD_PAY),
    "Cody Cannon": dict(_STD_PAY),
    "JC Pascual": dict(_STD_PAY),
    "Joe Logan": dict(_STD_PAY),
    "Steve McElwee": dict(_STD_PAY),
    "David Robinson": dict(_STD_PAY, schedule="The schedule is Monday through Friday "
                                              "11:00AM to 8:00PM, Saturdays 9:00AM to "
                                              "6:00PM."),
    "Juan Botero": dict(_STD_PAY, schedule_check="Would that schedule work for you?",
                        schedule="The schedule is Monday through Friday, from 10:00AM to "
                                 "8:30PM, Saturdays 9:00AM to 6:00PM."),
    # 2026-10-19 (Camila): Omar's script (Kalkan Marketing, 24153) is Rafael's word
    # for word -- same pay, 40 hrs + Saturdays, call before 5pm, attire + notebook
    "Omar Mohammad": {},
    # 2026-10-29 (Camila): Andre's own script is in his channel's folder; until
    # script_watch reads it there, he's on Rafael's (so it reads it on first look)
    # Andre Burton out 2026-12-09: office closed (Eve).
    # 2026-10-29 (Eve): same for the offices added to office_post 10/28
    # 2026-12-16: the script on Camila's office sheet is the Profits one
    # (books the 2nd round on the call, no pay in the 1st round)
    "Frank Matos": {"format": "profits"},
    # 2026-12-16: their PDFs on Camila's sheet carry the standard pay
    "Nicolas Lujan": dict(_STD_PAY),
    "Hasan Salame": dict(_STD_PAY),
    # 2026-11-23 (Eve): no script of their own yet -> Rafael's. Listed so
    # script_watch reads their channel and switches them (and re-grades the
    # last 14 days) the day one is filed there.
    "Algemar Kennel": {},
    # 2026-12-16 Camila's office sheet: Vincent's office uses Rashad's script
    "Vincent Dodson": dict(_STD_PAY, schedule_check="Would that schedule work for you?",
                           schedule="The schedule is Monday through Friday, from 11:00 AM "
                                    "to 8:30 PM and Saturdays 9:00 AM to 4:00 PM."),
    # 2026-12-16 Camila's office sheet: offices that were graded as "standard"
    # with no entry. Their pay / hours / city come from office_facts.json.
    "José Velazquez": {"format": "profits"},      # his sheet script = Profits (12/16)
    "Miguel Zaragoza": {"entry": "$800 - $1200"},     # his PDF (10/22)
    "Joshua Ghorbani": dict(_STD_PAY),
    "Oren Shezab": {},
    "Kareem Sultan": {},
    # 2026-10-09: Tre's new script (Eve) -- no pay, 40 hrs + Saturdays, North Houston
    "Tre Mitchell": {"format": "tre"},
    # Scripts shaped differently from Rafael's -- see FORMATS below.
    # 2026-12-16 (Megan: "use whatever is linked on the sheet"): the script on
    # Camila's office sheet is the Profits one word for word -- books the 2nd
    # round on the call (9:30, 10 or 10:30). The 10/12 "colten" format is unused.
    "Colten Wright": {"format": "profits"},
    **{o: {"format": "profits"} for o in ("Jairo Ruiz", "George Delgado", "Samuel Acay")},
    # 2026-12-16: Drew's script on Camila's office sheet is Eveliz's word for
    # word (the call before 5pm, nothing booked on the call)
    "Drew Tepper": {"format": "profits_no_booking"},
    # 2026-11-04 (Camila): Eveliz's new script -- same Profits lines, but the 2nd
    # round is no longer booked on the call (the standard 5pm wrap-up instead)
    "Eveliz Wright": {"format": "profits_no_booking"},
    "Roshan Ahmad": {"format": "highline"},
    # 2026-12-16 (Megan: "use whatever is linked on the sheet"): the sheet links
    # the BOX script, Roshan's word for word. Priscilla's 10/19 revision
    # ("highline_ryan") is unused.
    "Ryan McSpadden": {"format": "highline"},
    "Ellen Dent": {"format": "ellen", "schedule_check": "Is that alright with you?",
                   "schedule": "So regarding schedule, we work Mondays through Fridays "
                               "8:00 to 6:00, Saturdays 9:00 to 6:00."},
    "Carlos Hidalgo": {"format": "carlos", "entry": "$1200 - $2000", "assistant": "150k",
                       "executive": "$250k a year", "executive_short": "$250k"},
}
# ZOOMS INFO spells some owners differently from the script's file name
OWNER_ALIASES = {"raf hidalgo": "Rafael Hidalgo", "nii tagoe": "Nii Teiko",
                 "max amed": "Max Aden", "geoge delgado": "George Delgado",
                 "joseph logan": "Joe Logan", "lamar mitchell": "Tre Mitchell",
                 # Camila's office sheet (2026-12-16) and other spellings
                 "omar mohammed": "Omar Mohammad", "jose velazquez": "José Velazquez",
                 "jose velasquez": "José Velazquez", "josé velasquez": "José Velazquez",
                 "oren shesab": "Oren Shezab", "oren shezaf": "Oren Shezab",
                 "oren shesab/jean": "Oren Shezab", "kareen sultan": "Kareem Sultan",
                 "kareem abdul sultan": "Kareem Sultan"}

# Offices whose script isn't Rafael's shape (Camila's PDFs, 2026-10-07). Each
# one says which scorecard items its script doesn't have ("na": not counted,
# so an interviewer isn't marked down for a part her script leaves to the 2nd
# round), which script portions it drops, the lines that read differently, and
# the rules that change. Score = % of the items that DO apply.
#   profits  -- Profits Management (Jairo, Drew, George, Samuel):
#               no pay in the 1st round, the 2nd round is booked on the call.
#   profits_no_booking -- Eveliz's (2026-11-04): profits, but with the standard
#               wrap-up (the one in build()).
#   highline -- Highline Management (Roshan): pay, hours and commute all
#               wait for the 2nd round.
#   highline_ryan -- Priscilla's revised Highline script (Ryan, 2026-10-19):
#               same shape, B2B energy pitch, 3 check-ins, promote from within.
#   ellen    -- Ellen's: pay only if they ask ($1,000-2,500/wk), own hours.
#   tre      -- Tre's (2026-10-09): pay waits for the 2nd round, standard 40 hrs
#               + Saturdays, North Houston, wrap-up without attire/notebook.
#   colten   -- Colten's (2026-10-12): Rafael's lines (6-8 months, call before 5pm,
#               attire + notebook) but no pay in the 1st round; 2 check-ins.
#   carlos   -- Carlos': own pay numbers, no schedule or commute in the 1st round,
#               2nd round tomorrow in person in Grand Prairie.
_PROFITS_WRAP = ("The second interview will be in person, so you can come to the office, "
                 "meet the manager... Would you like to move forward with a second "
                 "interview? Are you available tomorrow or the day after? ... Which time "
                 "works best for you? ... You will receive all the important information, "
                 "including the office address and interview details, by email and text "
                 "message. If you have any problems before your second interview, please let "
                 "us know as soon as possible, since the hiring manager will be expecting you.")
_NO_PAY_RULE = ("YES if she quoted any pay number at all -- this office leaves the pay "
                "for the 2nd round. NO if she quoted none.")
FORMATS = {
    "profits": {
        "na": {"pay"},
        # its intro: the 2nd round "cover[s] more of the day to day ... the
        # advancements and promotions someone can expect within their 1st year"
        "later": ["the day-to-day details", "the promotions in the 1st year"],
        "drop": {"pay_entry", "pay_assistant", "pay_executive"},
        "lines": {
            "face_to_face": "All interactions with them are face to face, so we do not do "
                            "call center work or anything like that.",
            "management": "Ultimately we want to put someone into that management role "
                          "within 6 months to oversee one of our big clients.",
            "commute": "Remember that we are located in CITY (send the address via zoom "
                       "chat), is that a sustainable commute for you for an everyday job?",
            "check_ins": "Does this sound aligned with what you are looking for? / Is that "
                         "alright with you?",
            "wrap_up": _PROFITS_WRAP,
        },
        "keys": {
            "face_to_face": "face to face with clients / not a call center",
            "check_ins": "both questions",
            "wrap_up": "offering the 2nd interview for tomorrow or the day after, booking a "
                       "day and time for it, that the address and details come by email and "
                       "text, and 'the hiring manager will be expecting you'",
        },
        "rules": {
            "off_script_pay": _NO_PAY_RULE,
            "management": "YES if she said the goal is a management role within about 6 "
                          "months.",
            "wrap_up": "YES only if she offered the 2nd interview, offered tomorrow or the "
                       "day after for it, booked a day and time on the call, said the details "
                       "come by email and text, and asked them to let you know of any problem "
                       "because the hiring manager will be expecting them. Missing any = NO. "
                       "(An applicant who can't make tomorrow or the day after may book a "
                       "later day: offering the soon days first is what counts.)",
            "cancel_ok": "YES if she told applicants it's fine, okay or no problem to cancel or "
                         "reschedule the 2nd interview. The script's \"if you have any problems "
                         "before your second interview, please let us know as soon as "
                         "possible, since the hiring manager will be expecting you\" is NOT "
                         "this flag. NO if she only offered another day or time to an "
                         "applicant who said the one offered doesn't work for them.",
            "check_ins": "YES only if she asked both check-in questions (aligned with what "
                         "you're looking for? / schedule alright?). Missing any = NO.",
        },
    },
    "highline": {
        "na": {"pay", "schedule", "commute"},
        "drop": {"pay_entry", "pay_assistant", "pay_executive", "schedule", "commute"},
        "lines": {
            "face_to_face": "We don't do any cold calls, blast emails, or snail mail. "
                            "Everything we do is person to person, face to face.",
            "management": "We are definitely looking for someone who wants to grow into "
                          "higher level roles... in order to get to that management "
                          "position, we only promote from within.",
            "check_ins": "Is the face to face side of customer service, sales, and "
                         "marketing, something you would be comfortable doing? / Is "
                         "management something that aligns with your goals?",
            "wrap_up": "If we are moving forward with your profile, we will be reaching out "
                       "today before 5 p.m. in order to book this second interview with "
                       "you... have your phone on you... If you don't receive a call/text "
                       "back it does mean we decided to move in a different direction.",
        },
        "keys": {
            "face_to_face": "everything is person to person, face to face (no cold calls)",
            "management": "growing into management, promoting from within",
            "check_ins": "both questions",
            "wrap_up": "the 2nd round is tomorrow, the call or text before 5pm today to book "
                       "it, keep your phone on you, and 'if you don't hear back we went a "
                       "different direction'",
        },
        "rules": {
            "off_script_pay": _NO_PAY_RULE,
            "management": "YES if she said they promote from within and the goal is to grow "
                          "into management.",
            "wrap_up": "YES only if she said the 2nd round is tomorrow (anywhere in the "
                       "interview -- the script says it in the intro), that they reach out "
                       "before 5pm today to book it, to keep their phone on them, and that no "
                       "call/text means a different direction. Missing any = NO.",
            "check_ins": "YES only if she asked both (comfortable with the face to face "
                         "side? / does management align with your goals?). Missing any = NO.",
        },
    },
    "highline_ryan": {
        "na": {"pay", "schedule", "commute"},
        "drop": {"pay_entry", "pay_assistant", "pay_executive", "schedule", "commute"},
        "lines": {
            "face_to_face": "One of our biggest differentiators is that we are face-to-face "
                            "with business owners securing contracts that otherwise wouldn't "
                            "be acquired.",
            "management": "We only promote from within the company, just on a much faster "
                          "track [If they ask, 6-12 months]. We don't hire any outside "
                          "managers...",
            "check_ins": "Do you feel like face-to-face conversations with business owners "
                         "would be something you feel comfortable with? / Is management and "
                         "leadership something that aligns with your long-term goals? / Do "
                         "you feel like this is something you could see yourself doing with "
                         "the proper training?",
            "wrap_up": "If we do decide to move forward with your application, we will be "
                       "reaching out later today before 5 p.m. to set up a second-round "
                       "interview... have your phone on you for the next couple of hours... "
                       "If you don't receive a call/text back, it means we decided to move "
                       "in a different direction.",
        },
        "keys": {
            "face_to_face": "face to face with business owners",
            "management": "promoting from within (no outside managers)",
            "check_ins": "each of the three questions",
            "wrap_up": "reaching out before 5pm today to set up the 2nd round, and 'if you "
                       "don't get a call/text we went a different direction'",
        },
        "rules": {
            "off_script_pay": _NO_PAY_RULE,
            "management": "YES if she said they only promote from within and the goal is to "
                          "grow into management / leadership (the 6-12 months only if asked).",
            "wrap_up": "YES only if she said they reach out before 5pm today to set up the "
                       "2nd round and that no call/text means a different direction. "
                       "Missing any = NO.",
            "check_ins": "YES only if she asked all three (comfortable face to face with "
                         "business owners? / management and leadership align with your "
                         "goals? / see yourself doing it with the proper training?). "
                         "Missing any = NO.",
        },
    },
    "ellen": {
        "na": {"pay"},
        "drop": {"face_to_face", "pay_entry", "pay_assistant", "pay_executive"},
        "lines": {
            "management": "We're looking for someone that can start off entry-level and be "
                          "trained into a management role within the first six months of "
                          "being with us.",
            "check_ins": "Does this sound aligned with what you are looking for? / Is that "
                         "alright with you?",
        },
        "keys": {"check_ins": "both questions"},
        "rules": {
            "off_script_pay": "YES if any pay number she quoted differs from the script (said "
                              "only if they ask: paid weekly; 2 weeks of paid training at $800 "
                              "a week; then performance-based with no cap -- average "
                              "performers $1,500+ a week, top performers $2,500, some $3,000 "
                              "a week; management $160,000-180,000 a year). NO if she quoted "
                              "no numbers at all.",
            "base_pay": "YES if she offered a base pay, hourly pay or salary for the "
                        "ENTRY-LEVEL role. The script's paid training ($800 a week for the first "
                        "2 weeks) is NOT a flag.",
            "management": "YES if she said the goal is a management role within about 6 "
                          "months.",
            "check_ins": "YES only if she asked both check-in questions (aligned with what "
                         "you're looking for? / schedule alright?). Missing any = NO.",
        },
    },
    "tre": {
        "na": {"pay"},
        "drop": {"pay_entry", "pay_assistant", "pay_executive"},
        "lines": {
            "face_to_face": "All interactions with them are face to face.",
            "commute": "Remember that we are located in North Houston, is that a "
                       "sustainable commute for you for an everyday job?",
            "check_ins": "Does this sound aligned with what you are looking for? / Is that "
                         "alright with you?",
            "wrap_up": "If you are selected you'll get a phone call before 5pm today from our "
                       "recruitment team in order to schedule a 2nd interview. If you don't "
                       "get a phone call it just means we went a different direction.",
        },
        "keys": {
            "face_to_face": "all interactions with clients are face to face",
            "check_ins": "both questions",
            "wrap_up": "the call before 5pm today to schedule the 2nd interview, and 'if you "
                       "don't get a call we went a different direction'",
        },
        "rules": {
            "off_script_pay": _NO_PAY_RULE,
            "wrap_up": "YES only if she said the call comes before 5pm today to schedule the "
                       "2nd interview and \"if you don't get a call we went a different "
                       "direction\". Missing any = NO.",
            "check_ins": "YES only if she asked both check-in questions (aligned with what "
                         "you're looking for? / schedule alright?). Missing any = NO.",
        },
    },
    "colten": {
        "na": {"pay"},
        "drop": {"pay_entry", "pay_assistant", "pay_executive"},
        "lines": {
            "face_to_face": "All interactions with them are face to face, so we do not do "
                            "call center work or anything like that.",
            "check_ins": "Does this sound aligned with what you are looking for? / Is that "
                         "alright with you?",
        },
        "keys": {
            "face_to_face": "face to face with clients / not a call center",
            "check_ins": "both questions",
        },
        "rules": {
            "off_script_pay": _NO_PAY_RULE,
            "check_ins": "YES only if she asked both check-in questions (aligned with what "
                         "you're looking for? / schedule alright?). Missing any = NO.",
        },
    },
    "carlos": {
        "na": {"schedule", "commute"},
        "drop": {"face_to_face", "schedule", "commute"},
        "lines": {
            "management": "Ultimately we want to put someone into that management role "
                          "within 6 months to oversee one of our big clients.",
            "pay_entry": "For entry level team members and account managers on average they "
                         "make about $1200 to $2000 a week and people get paid weekly. Which "
                         "translates into $57k - $96k a year just starting off.",
            "pay_assistant": "As soon as someone gets into that assistant manager position "
                             "they make about 150k a year.",
            "pay_executive": "At the management position it is $250k a year.",
            "check_ins": "Overall, is that a comfortable compensation rate for you? / "
                         "Overall is this an industry that aligns with what you're looking "
                         "for?",
            "wrap_up": "We are conducting these interviews tomorrow in person at our Grand "
                       "Prairie office. If you were to be selected would you be able to make "
                       "it? ... I would recommend dressing business professional for that and "
                       "bringing a notebook and pen. If you are selected you'll get a phone "
                       "call before 5pm. If you don't get a phone call it just means we went "
                       "a different direction.",
        },
        "keys": {
            "pay_entry": "the $1,200-2,000 weekly average",
            "pay_assistant": "the $150k for assistant manager",
            "check_ins": "both questions",
            "wrap_up": "the 2nd interview tomorrow in person in Grand Prairie, business "
                       "professional attire, notebook and pen, the call before 5pm, and "
                       "'if you don't get a call we went a different direction'",
        },
        "rules": {
            "base_pay": "YES if she promised a fixed base pay, hourly pay or salary for the "
                        "ENTRY-LEVEL role. The script's answer when asked -- \"there is "
                        "potential for a base salary based on background and experience, "
                        "plus bonuses and commission\" -- is NOT a flag.",
            "off_script_pay": "YES if any pay number she quoted differs from the script "
                              "(entry $1,200-2,000 a week = $57-96k a year, Assistant Manager "
                              "$150k, management $250k). NO if she quoted no numbers at all.",
            "management": "YES if she said the goal is a management role within about 6 "
                          "months.",
            "wrap_up": "YES only if she said the 2nd interview is tomorrow in person in Grand "
                       "Prairie, business professional attire, notebook and pen, the call "
                       "before 5pm, and no call = different direction. Missing any = NO.",
            "check_ins": "YES only if she asked both (comfortable compensation? / does the "
                         "industry align with what you're looking for?). Missing any = NO.",
            "pay": "YES if she explained the pay for the entry-level role (the $1,200-2,000 "
                   "weekly average, paid weekly). NO if pay was never explained.",
        },
    },
}

# Everything in "profits" except its wrap-up: no wrap_up entry here = the
# standard one in build() (and the standard cancel rule: no "let us know").
FORMATS["profits_no_booking"] = {
    part: ({k: v for k, v in FORMATS["profits"][part].items() if k not in ("wrap_up", "cancel_ok")}
           if isinstance(FORMATS["profits"][part], dict) else FORMATS["profits"][part])
    for part in FORMATS["profits"]}

# A script changed in Slack (script_watch.py, Camila 2026-10-12) -> the model's
# reading of it, saved on the machine that grades. Wins over the lines above
# for that office; delete its entry to go back to the hand-written one.
OVERRIDES = Path(__file__).resolve().parents[2] / "output" / "first_round_scorecards" \
    / "script_overrides.json"
_HAND_OFFICES = dict(OFFICES)


def load_overrides() -> None:
    try:
        saved = json.loads(OVERRIDES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    OFFICES.clear()
    OFFICES.update(_HAND_OFFICES)
    for office, o in saved.items():
        if office in OFFICES:
            OFFICES[office] = {"format": f"auto:{office}", "mon_fri_ok": o.get("mon_fri_ok", False)}
            FORMATS[f"auto:{office}"] = {"na": set(o["na"]), "drop": set(o["drop"]),
                                         "lines": o["lines"], "keys": o["keys"],
                                         "rules": o["rules"]}


load_overrides()


def office_for(owner: str) -> str:
    """The OFFICES key for an owner as ZOOMS INFO writes it ('Raf Hidalgo\\n2nd
    funnel', 'Nii Tagoe'), or '' when that office has no script of its own."""
    lines = (owner or "").strip().splitlines()
    first = " ".join(lines[0].lower().split()) if lines else ""
    if first in OWNER_ALIASES:
        return OWNER_ALIASES[first]
    return next((k for k in OFFICES if k.lower() == first), "")


def _money(x: str) -> str:
    """'$900 - $1200' -> '$900-1,200', '65k - 75k' -> '$65-75k' (for the rules)."""
    if "-" not in x:                                    # one number ('150k')
        return "$" + x.strip().lstrip("$")
    a, b = [p.strip().lstrip("$") for p in x.split("-")]
    if a.endswith("k") and b.endswith("k"):
        return f"${a[:-1]}-{b}"
    return f"${int(a):,}-{int(b):,}"


# Camila's office sheet (office_facts.py): pay yes/no, hours and city per office
FACTS = office_facts.load()
_PAY_PORTIONS = {"pay_entry", "pay_assistant", "pay_executive"}


def _with_facts(office: str, o: Dict, fmt: Dict) -> tuple:
    """The office's script with Camila's sheet laid on top (copies; the tables
    above are never changed). Pay NO = pay not graded, like the scripts that
    save it for the 2nd round. Her hours replace only the standard 40-hours
    line: an office whose own script spells out its hours keeps them."""
    f = FACTS.get(office)
    if not f:
        return o, fmt
    o = dict(o)
    own_hours = (o["schedule"] != _STD_40 or "schedule" in fmt.get("lines", {})
                 or "schedule" in fmt.get("na", ()))
    if f.get("schedule") and not own_hours:
        o["schedule"] = f["schedule"]
        o["schedule_check"] = "Would that schedule work for you?"
        # some of these offices' PDFs still read the 40-hours line: either counts
        o["schedule_alt"] = _STD_40
    if not f.get("pay", True) and "pay" not in fmt.get("na", ()):
        fmt = {"na": set(fmt.get("na", ())) | {"pay"},
               "drop": set(fmt.get("drop", ())) | _PAY_PORTIONS,
               "lines": dict(fmt.get("lines", {})), "keys": dict(fmt.get("keys", {})),
               "rules": {**fmt.get("rules", {}), "off_script_pay": _NO_PAY_RULE}}
        fmt["lines"].setdefault("check_ins", "Does this sound aligned with what you are "
                                             f"looking for? / {o['schedule_check']}")
    return o, fmt


VERBIAGE_COST = 0.5                 # items lost per portion in the wrong words

# The standard ending (Megan, 2026-12-09)
WRAP_UP = ("If you're selected, you'll get a call before 5pm to book your final interview, "
           "and we'll aim for tomorrow. Is morning or afternoon better? It's in person: "
           "you'll meet the manager and see what the day looks like. I would recommend "
           "dressing business professional attire for that and bringing a notebook and pen. "
           "If you don't get a phone call it just means we went a different direction.")


def _pushed_rule(later: List[str]) -> str:
    """Megan, 2026-12-09: nothing gets put off to the 2nd interview -- every
    question is answered on the call. What the office's own script saves for
    the 2nd round is the one exception (saying so is following the script)."""
    out = ("YES if she put something off to the 2nd interview instead of covering or "
           "answering it on this call -- a question an applicant asked (\"we'll go over "
           "that in the 2nd interview\", \"the manager will explain that\") or a part of "
           "the script (\"pay will be covered in the second interview\"). NO if she "
           "answered every question and covered the script herself.")
    out += (" The script's own intro saying the 2nd interview goes into more detail (the "
            "day-to-day, promotions, more on the schedule and pay) is NOT this flag.")
    if later:
        out += (f" This office's script itself leaves these for the 2nd round: "
                f"{', '.join(later)}. Saying those come in the 2nd interview is following "
                f"the script, NOT this flag.")
    return out


def _check_ins_rule(pay_in_round: bool) -> str:
    """The check-in item: any wording counts; the pay check-in only after the pay."""
    out = ("YES if she checked in with the applicants -- asked if this fits what they are "
           "looking for, if it makes sense, if it sounds good, or if it works for them. Any "
           "wording counts; it does not have to match the script.")
    if pay_in_round:
        out += (" Once she explained the pay, she must also have asked if the pay works for "
                "them (in any words, like \"is this a comfortable compensation rate for "
                "you?\"). If she never explained the pay, do NOT count the missing pay "
                "check-in here: it is already counted under explaining the pay."
                " NO only if she never checked in at all, or explained the pay and never "
                "asked if it works for them.")
    else:
        out += " NO only if she never checked in at all."
    return out


def build(office: str = "") -> Dict:
    """The script portions, prompt pieces and system prompt for one office
    ('' or an office with no script of its own = Rafael's)."""
    office = office if office in OFFICES else ""
    o = {**DEFAULT, **OFFICES.get(office, {})}
    o, fmt = _with_facts(office, o, FORMATS.get(o.get("format", ""), {}))
    sched_bits = ("day shifts, 40 hours a week and Saturdays" if o["schedule"] == _STD_40
                  else "the days and hours of this schedule")
    # The script, cut into the portions an interviewer can skip (Rafael,
    # 2026-09-30: "skipped portions: 5", each with the script line she skipped).
    # Same granularity he counted by hand: the three check-ins are ONE portion,
    # the whole wrap-up is ONE. A portion said only in part counts as skipped,
    # like the must-dos. Not scored -- it's the list she re-reads before the
    # next interview. The line shown is copied from here, never written by the model.
    portions = [
        # every office's PDF (Camila's sheet, 12/16) says it this way
        ("face_to_face", "All interactions with them are face to face, so we do not do "
                         "call center work or anything like that."),
        ("management", "Ultimately we want to put someone into a Management role within "
                       "6-8 months to manage their own team and clients."),
        ("pay_entry", "For entry level team members we start with a weekly paycheck, this "
                      "is a performance based-role with an average paycheck from "
                      f"{o['entry']} plus bonuses and commission."),
        ("pay_assistant", "As soon as someone gets into that assistant manager position "
                          "(within the first 4-6 months) we move to a salary role, "
                          f"between {o['assistant']} a year."),
        ("pay_executive", "At the Executive Manager position ... we are talking about "
                          f"{o['executive']}."),
        ("schedule", o["schedule"]),
        ("commute", "Remember that we are located in (CITY), is that a sustainable commute "
                    "for you for an everyday job?"),
        ("check_ins", "Does this sound aligned with what you are looking for? / "
                      + ("Overall, is this a comfortable compensation rate for you? / "
                         if o["pay_check_in"] else "") + o["schedule_check"]),
        # Megan 2026-12-09: the new ending books a time (tomorrow, morning or
        # afternoon) and says what happens there; attire, notebook and
        # "different direction" stay. Offices with a wrap-up of their own
        # (FORMATS lines, a script read by script_watch) keep theirs.
        ("wrap_up", WRAP_UP),
    ]
    if fmt:
        portions = [(k, fmt.get("lines", {}).get(k, text)) for k, text in portions
                    if k not in fmt.get("drop", ())]
    city = (FACTS.get(office) or {}).get("city")
    if city:          # the commute line names the office's own city
        portions = [(k, t.replace("(CITY)", city).replace("in CITY ", f"in {city} ")
                     if k == "commute" else t) for k, t in portions]
    line = dict(portions)
    if not fmt:
        script = f"""\
COMPANY BACKGROUND (key lines)
- "The positions we are looking to fill are in-person, full time ... {line['face_to_face']}"
- "{line['management']}" -> then check-in: "Does this sound aligned with what you are looking for?"

PAY STRUCTURE
- "{line['pay_entry']}"
- "{line['pay_assistant']}"
- "{line['pay_executive']}"
- check-in: "Overall, is this a comfortable compensation rate for you?"

SCHEDULE
- "{o['schedule']} {o['schedule_check']}"
- "{line['commute']}"

WRAP UP
- "{line['wrap_up']}"
"""
    else:
        # a differently shaped script: its key lines in order, and what it
        # leaves for the 2nd round (those items aren't counted)
        later = [SHORT[k] for k, _, _ in ITEMS if k in fmt["na"]]
        script = ("KEY LINES (in order)\n"
                  + "".join(f'- "{text}"\n' for _, text in portions)
                  + f"This script does NOT cover these in the 1st round: {', '.join(later)}.\n")
    mon_fri = ("NO -- this office's script itself says Monday to Friday, so "
               "saying it is following the script." if o["mon_fri_ok"] else
               "YES if she said Monday to Friday only.")
    sched_rule = ("YES only if she covered full time, in person / day shifts and the 40 "
                  "hours (Saturdays for bonuses)" if o["schedule"] == _STD_40 else
                  "YES only if she covered the schedule as the script says it (the days "
                  "and the hours)")
    if o.get("schedule_alt"):
        sched_rule += (" -- or the 40-hours line its PDF also has (full time, in person / "
                       "day shifts, 40 hours, Saturdays for bonuses): either counts")
        sched_bits += " (or: day shifts, 40 hours a week and Saturdays)"
    rule = {
        "retail": "YES only if she said the job is inside a retail store.",
        "office_job": _OFFICE_JOB,
        "base_pay": "YES if she offered a base pay, hourly pay or salary for the "
                    "ENTRY-LEVEL role. \"Salary\" for the Assistant Manager role is the "
                    "script wording -- that is NOT a flag.",
        "nine_to_five": "YES if she said the hours are 9 to 5.",
        "mon_fri": mon_fri,
        "off_script_pay": "YES if any pay number she quoted differs from the script (entry "
                          f"{_money(o['entry'])} average weekly paycheck, Assistant Manager "
                          f"{_money(o['assistant'])} a year, Executive Manager "
                          f"{o['executive_short']}+). NO if she quoted no numbers at all.",
        "cancel_ok": "YES if she told applicants it's fine, okay or no problem to cancel or "
                     "reschedule the 2nd interview (e.g. \"if anything comes up it's fine to "
                     "cancel or reschedule\"). NO if she only offered another day or time to an "
                     "applicant who said the one offered doesn't work for them.",
        "management": "YES if she said the goal is a management role within about 6-8 "
                      "months (\"six months\" is close enough).",
        "commute": "YES only if she asked whether the commute works for an EVERYDAY job. "
                   "Asking only about getting to the 2nd interview = NO.",
        "schedule": f"{sched_rule}. Skipped or partial = NO.",
        "wrap_up": "YES only if she said ALL of these: a call before 5pm to book the final "
                   "(2nd) interview; that they aim for tomorrow; asked whether morning or "
                   "afternoon is better; that it's in person and they'll meet the manager and "
                   "see what the day looks like; business professional attire; notebook and "
                   "pen; and \"if you don't get a call we went a different direction\". "
                   "Missing any = NO. The old ending (a call before 5pm to schedule a 2nd "
                   "interview, with no tomorrow, no morning-or-afternoon question and no "
                   "meeting the manager) = NO.",
        "check_ins": "YES only if she asked the 3 check-in questions (aligned with what "
                     "you're looking for? / comfortable compensation? / schedule alright?). "
                     "Missing any = NO.",
        "pay": "YES if she explained the pay for the entry-level role (performance-based "
               "weekly paycheck, bonuses and commission). NO if pay was never explained.",
    }
    rule.update(fmt.get("rules", {}))
    na = set(fmt.get("na", ()))
    rule["pushed_to_2nd"] = _pushed_rule([SHORT[k] for k, _, _ in ITEMS if k in na]
                                         + list(fmt.get("later", ())))
    # Megan, 2026-12-09: any check-in in her own words counts ("Does this make
    # sense so far?" is the same as "Does this sound aligned?"), for every
    # office. The pay check-in only counts once she explained the pay -- a
    # missing pay section is already "explaining the pay", not marked twice.
    rule["check_ins"] = _check_ins_rule("pay" not in na and o["pay_check_in"])
    for k in na:
        rule[k] = ("NO -- this office's script leaves it for the 2nd round, so it isn't "
                   "counted. Note: \"Not in this office's 1st round script.\"")
    rules = ("How to answer each item (strictly YES or NO; partly done = NO):\n"
             + "".join(f"- {k}: {rule[k]}\n" for k, _, _ in ITEMS)
             + "Applicants asking indirect questions still count (e.g. \"are we going to "
               "be on the field?\" = asking if it's door to door).\n")
    # What makes a portion "said" at all. Missing one of these = skipped; all of
    # them there but the rest dropped or worded differently = incorrect verbiage.
    # (9/30 first run: the right $65-80k without "within 4-6 months" came back
    # as a skip -- Rafael counts that as said, just not word for word.)
    key_pieces = {
        "face_to_face": "face to face with clients / not a call center",
        "management": "a management role, with a time frame",
        "pay_entry": f"a weekly, performance-based paycheck with the {_money(o['entry'])} average",
        "pay_assistant": f"the {_money(o['assistant'])} salary for assistant manager",
        "pay_executive": f"the {o['executive_short']} for the top position",
        "schedule": sched_bits,
        "commute": "asking if the commute works for an EVERYDAY job",
        "check_ins": "each of the three questions",
        "wrap_up": "the call before 5pm to book the final interview, aiming for tomorrow, "
                   "asking morning or afternoon, in person to meet the manager and see the "
                   "day, business professional attire, notebook and pen, and 'if you don't "
                   "get a call we went a different direction'",
    }
    key_pieces.update(fmt.get("keys", {}))
    key_pieces["check_ins"] = ("a check-in asking if this fits them, in any words (a reworded "
                               "check-in is never incorrect verbiage)"
                               + ("; and, once she explained the pay, one asking if the pay "
                                  "works for them" if "pay" not in na and o["pay_check_in"]
                                  else ""))
    key_pieces = {k: key_pieces[k] for k, _ in portions}
    portion_keys = "\n".join(f"- {k}: {key_pieces[k]}" for k, _ in portions)
    whose = (f"This interview is for {office}'s office: grade it against THEIR script "
             "below (the pay numbers and the schedule are that office's own).\n\n"
             if office else "")
    system = f"""You audit 1st round group job interviews (Zoom, recorded by Fathom) for a door-to-door sales company. The interviewer follows a script; you check the transcript against it for the hiring manager, who uses it to coach the interviewer.

The interviewer is the speaker named in the request (the Zoom account name, e.g. "ARS ZOOM 12"). Everyone else is an applicant. Several interviewers can share one Zoom account, so put the interviewer's first name in interviewer_name as she introduces herself ("My name is ___, I'm one of the hiring managers"); leave it empty if she never says it -- never guess. The transcript is machine-made: names and numbers can be misheard, so judge by meaning, not exact words.

{whose}THE SCRIPT
{script}
{rules}
For every item write a note of 1-3 sentences in plain English: what she actually said, as a quote with its timestamp (like @12:29), and -- when it falls short -- what the script says instead. If the item never came up, say so. Then 2 or 3 short coaching points for the interviewer: most important first, what to fix and what to keep doing. Never coach on the wording of a check-in question: any check-in in her own words counts (\"Does this make sense?\" is as good as \"Does this sound aligned with what you are looking for?\").

Then list in skipped_portions every script portion she did not say the way the script says it, by its key, with a kind. Each portion's KEY pieces:
{portion_keys}
Kinds:
- skipped: she never said it, or left out one of its KEY pieces.
- incorrect_verbiage: every KEY piece is there, but something else in the portion is wrong or left out -- a different number, time frame or title, or a detail of the script line dropped (e.g. "six months" for "6-8 months", "management role" for "Executive Manager", the assistant manager salary without "within the first 4-6 months"). Ordinary rephrasing that keeps every fact of the line is NOT incorrect verbiage: leave it off the list.
note = one short sentence: for skipped, what she said instead or that it never came up; for incorrect_verbiage, her exact words as a quote. Always with the timestamp. Empty list if she said every portion right.

Also list the applicants' questions on these topics, each with the interviewer's answer as said (quote + timestamp): door to door / field work, benefits, flexible schedule, is this a scam, hourly pay, working in a specific city. Leave the list empty if none came up.

Plain, simple words -- the readers are not technical.

If the recording is not a 1st round interview (empty, a test, a different kind of meeting, or it stops before the interview really starts), set is_interview to false and explain in not_interview_reason."""
    return {"portions": portions, "script": script, "rules": rules,
            "key_pieces": key_pieces, "system": system, "na": na}


# The default (Rafael's script) -- what an office with no script is graded on
_DEFAULT = build()
PORTIONS = _DEFAULT["portions"]
SCRIPT = _DEFAULT["script"]
RULES = _DEFAULT["rules"]
KEY_PIECES = _DEFAULT["key_pieces"]
SYSTEM = _DEFAULT["system"]

_ITEM_SCHEMA = {"type": "object", "additionalProperties": False,
                "required": ["happened", "note"],
                "properties": {"happened": {"type": "boolean"}, "note": {"type": "string"}}}
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["is_interview", "not_interview_reason", "interviewer_name", "applicants",
                 "items", "skipped_portions", "coaching", "applicant_questions"],
    "properties": {
        "is_interview": {"type": "boolean"},
        "interviewer_name": {"type": "string"},
        "not_interview_reason": {"type": "string"},
        "applicants": {"type": "array", "items": {"type": "string"}},
        "items": {"type": "object", "additionalProperties": False,
                  "required": [k for k, _, _ in ITEMS],
                  "properties": {k: _ITEM_SCHEMA for k, _, _ in ITEMS}},
        # a list of keys, not one yes/no object per portion: nine more nested
        # objects made the API reject the schema ("compiled grammar is too
        # large", 2026-09-30)
        "skipped_portions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["portion", "kind", "note"],
            "properties": {"portion": {"type": "string", "enum": [k for k, _ in PORTIONS]},
                           "kind": {"type": "string",
                                    "enum": ["skipped", "incorrect_verbiage"]},
                           "note": {"type": "string"}}}},
        "coaching": {"type": "array", "items": {"type": "string"}},
        "applicant_questions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["topic", "question", "answer"],
            "properties": {"topic": {"type": "string"}, "question": {"type": "string"},
                           "answer": {"type": "string"}}}},
    },
}


# ---- The NEW 1st round script: Valentina only (a test) ------------------------
# Megan, 2026-12-14: "I am trying out a new script only for Valentina so I want
# to make an auditor check just for her that is different than the others" /
# "I just want to change how she is graded using the new script". The script is
# Megan's final one of 2026-12-10 (output/1st-round-script/, no Q&A round, a
# 5-7 minute chit-chat); Valentina Rusconi has used it since 2026-12-11. Her
# checklist follows it part by part. The red flags are everyone's; the must-dos
# are the new script's parts. Everyone else stays on build() above.
NEW = "new"
NEW_SCRIPT_FOR = {"Valentina"}          # first name, as her thread is called (run.interviewer)
NEW_SCRIPT_NAME = "New 1st round script (Valentina's test)"
NEW_ITEMS = [it for it in ITEMS if it[2] == "red"] + [
    ("intro", "Did she do the intro (her name, what today looks like, the one-on-one next step)?",
     "must"),
    ("chit_chat", "Did she do the chit-chat (where they're joining from, the weekend, best job, "
                  "our website)?", "must"),
    ("management", "Did she talk about the management training program?", "must"),
    ("strengths", "Did she ask each person their biggest strength and about leading?", "must"),
    ("looking_for", "Did she cover the 4 things we look for (work ethic, professionalism, good "
                    "student, positive attitude)?", "must"),
    ("pay", "Did she explain the pay?", "must"),
    ("schedule", "Did she cover the schedule (full time, in person, face to face, 40 hrs, some "
                 "weekends)?", "must"),
    ("commute", "Did she check the EVERYDAY commute?", "must"),
    ("check_ins", "Did she ask the check-in questions?", "must"),
    ("start_date", "Did she ask everyone's start date?", "must"),
    ("wrap_up", "Did she do the wrap-up script?", "must"),
]
SHORT.update({
    "intro": "the intro",
    "chit_chat": "the chit-chat",
    "strengths": "strengths and leadership questions",
    "looking_for": "the 4 things we look for",
    "start_date": "asking everyone's start date",
})
# every item of either scorecard, once per question (the board reads the audit
# docs back by their question text)
ALL_ITEMS = ITEMS + [it for it in NEW_ITEMS if it not in ITEMS]
# Where the recording starts: a recording that opens after the intro (or after
# the chit-chat) isn't marked down for what it never heard.
STARTS = ["at_start", "during_intro", "during_chit_chat", "later"]

NEW_WRAP_UP = ("If you're selected for that second interview, you'll get a call from us today "
               "before 5 PM to schedule your one-on-one meeting. We're aiming to do that second "
               "interview tomorrow, since we're looking to fill this position ASAP. Would a "
               "morning or afternoon time work better for you tomorrow? ... And that one-on-one "
               "would be at our office. You'd meet with one of our hiring managers, really see "
               "what the day-to-day looks like, and get into more of the details. Make sure you "
               "dress business professional, and bring a pen and a notebook and any questions "
               "that you jotted down. And if you don't get a call from us today, it just means "
               "we went in a different direction.")


def _weekly(x: str) -> str:
    """'$1000 - $1500' -> '$1,000 to $1,500' (how the new script says it)."""
    a, b = [int(p.strip().lstrip("$")) for p in x.split("-")]
    return f"${a:,} to ${b:,}"


def _yearly(x: str) -> str:
    """'65k - 80k' -> '$65,000 and $80,000'."""
    a, b = [int(p.strip().lstrip("$").rstrip("k")) for p in x.split("-")]
    return f"${a:,},000 and ${b:,},000"


def build_new(office: str = "") -> Dict:
    """The new script's portions, prompt and system prompt. Its words are the
    same for every office; the pay numbers are the office's own (the script:
    "Swap in your office's weekly numbers if they're different")."""
    office = office if office in OFFICES else ""
    own = {k: v for k, v in OFFICES.get(office, {}).items()
           if k in ("entry", "assistant", "executive_short")}
    o = {**DEFAULT, **own}
    try:
        entry, salary = _weekly(o["entry"]), _yearly(o["assistant"])
    except ValueError:                       # a pay line that isn't a range
        entry, salary = o["entry"], o["assistant"]
    top = o["executive_short"].replace("$250k", "$250,000")
    # Script lines she can skip or say in the wrong words (counted like the
    # old script's portions). The intro, chit-chat, strengths, the 4 things we
    # look for and the start date are graded by their items only: those are
    # her own words, never "incorrect verbiage".
    portions = [
        ("company", "We're a marketing and sales company. We started back in the early 2000s "
                    "... One of our top clients ... is AT&T ... A big reason for our growth is "
                    "that we've been able to help our clients increase their revenue ... by "
                    "taking over a whole department for them."),
        ("management", "We 100% promote from within. We've actually built a management "
                       "training program where everyone starts in an entry-level role and "
                       "learns the business from the ground up. The goal is for that "
                       "individual to be managing their own team for that client within 6 to "
                       "8 months."),
        ("pay_entry", "For our entry-level team members, it's a weekly paycheck, so you get paid "
                      "every Friday. This is a performance-based role, and the average "
                      f"paycheck is {entry} a week, plus bonuses and commission."),
        ("pay_manager", "As soon as someone moves into a management position, they also move "
                        f"into a salaried role, which starts between {salary} a year. "
                        "Remember, the goal is to get there in about 6 to 8 months."),
        ("pay_senior", "From there, there's room to move up into a senior management role. "
                       f"Those roles average {top} or more a year, and you can also get into "
                       "profit sharing."),
        ("schedule", "This is a full-time, in-person role, all done face to face with our "
                     "customers. So it's not a call center, and you're not sitting inside a "
                     "retail store. It's full-time, so 40 hours a week, and we do work some "
                     "weekend hours."),
        ("commute", "And our office, like I said, is here in (CITY). We're right off of (CROSS "
                    "STREETS). Is that a daily commute everyone can commit to?"),
        ("check_ins", "With the proper training, does that sound like something you guys "
                      "could see yourselves progressing through? / Does that line up with what "
                      "you're looking for? / Is everyone here looking for a full-time position?"),
        ("wrap_up", NEW_WRAP_UP),
    ]
    line = dict(portions)
    script = f"""\
INTRO
- Her name and that she's one of the hiring managers. What today looks like: getting to know them, then the company and what we look for. The next step, if it's a good fit, is a one-on-one interview where they get all the details (schedule, pay, day-to-day), so jot questions down. "Does anyone have any questions before we jump in?"

CHIT-CHAT (5 to 7 minutes, relationship building)
- "Where's everyone joining from today? Are you guys close to our ____ office?"
- "What's something you guys are looking forward to this weekend?" -- she answers first, then calls on people by name.
- "What's the best job you guys have ever had, and what made it so great?"
- "Did anybody get a chance to look at our website or social media? What stood out?" -- then each person who says yes, by name.

COMPANY AND GROWTH
- "{line['company']}"
- "{line['management']}"
- check-in: "It's a very fast-paced program, but with the proper training, does that sound like something you guys could see yourselves progressing through?"
- Each person, by name: "What do you think your biggest strength would be in a program like that?"
- "A big part of what we look for is leadership" -- then each person, by name, one question about leading (from their resume, or "tell me about a time you took the lead").

WHAT WE'RE LOOKING FOR (each with a check question)
- Work ethic ("This isn't a job where someone takes 8 hours of work and stretches it out to 40").
- Professionalism (we represent billion-dollar corporations; everyone dresses business professional).
- Being a good student (2 to 3 hours of personal development every day; the 6 to 8 month program).
- A positive attitude (things change a lot; see the opportunity, not just the problems).

PAY
- "{line['pay_entry']}"
- "{line['pay_manager']}"
- "{line['pay_senior']}"
- check-in: "So overall, starting off, it's {entry} a week. Does that line up with what you're looking for?"

SCHEDULE
- "{line['schedule']}"
- check-in: "Is everyone here looking for a full-time position?"
- "{line['commute']}"

WRAP UP
- Start date first, each person by name: "If you were offered the role, how soon would you be looking to start?"
- "{line['wrap_up']}"

This script has NO question round (no "tell me about yourself" Q&A): never mark her down for not doing one.
"""
    rule = {
        "retail": "YES only if she said the job is inside a retail store. Saying \"you're not "
                  "sitting inside a retail store\" is the script, NOT this flag.",
        "office_job": _OFFICE_JOB,
        "base_pay": "YES if she offered a base pay, hourly pay or salary for the ENTRY-LEVEL "
                    "role. The salary for the management role is the script wording -- that "
                    "is NOT a flag.",
        "nine_to_five": "YES if she said the hours are 9 to 5.",
        "mon_fri": "YES if she said Monday to Friday only (the script says some weekend hours).",
        "off_script_pay": "YES if any pay number she quoted differs from the script (entry "
                          f"{_money(o['entry'])} average weekly paycheck, management salary "
                          f"{_money(o['assistant'])} a year, senior management "
                          f"{o['executive_short']}+ a year). NO if she quoted no numbers at all.",
        "cancel_ok": "YES if she told applicants it's fine, okay or no problem to cancel or "
                     "reschedule the 2nd interview. NO if she only offered another day or time "
                     "to an applicant who said the one offered doesn't work for them.",
        "pushed_to_2nd": "YES if she put off something THIS script covers on the call -- the "
                         "pay numbers, the schedule, where the office is, what the company does "
                         "-- instead of answering it (\"the manager will explain the pay\"). NO "
                         "for what this script itself saves for the one-on-one: telling them to "
                         "jot questions down for it, or saying the one-on-one goes deeper into "
                         "the day-to-day and the details, is following the script.",
        "intro": "YES only if she said ALL of: her name and that she's one of the hiring "
                 "managers; what today looks like (getting to know them, then the company and "
                 "what we look for); and that the next step, if it's a good fit, is a "
                 "one-on-one interview where they get the details (schedule, pay, "
                 "day-to-day). Any words and any order count. Missing any = NO.",
        "chit_chat": "YES only if she asked the group all four chit-chat questions: where "
                     "everyone is joining from; something they're looking forward to this "
                     "weekend; the best job they've ever had; and whether anyone looked at our "
                     "website or social media (asking those who did what stood out). Any words "
                     "count. Missing any = NO. In the note, say about how many minutes the "
                     "chit-chat took, from the timestamps (the script says 5 to 7 minutes).",
        "management": "YES only if she said they promote from within, that everyone starts at "
                      "entry level in a management training program, and that the goal is "
                      "managing their own team within 6-8 months (\"six months\" is close "
                      "enough). Missing any = NO.",
        "strengths": "YES only if she asked EACH applicant, by name, what their biggest "
                     "strength would be in a program like that, AND asked each one a question "
                     "about leading (a team on their resume, or a time they took the lead). "
                     "Skipping anyone or either question = NO.",
        "looking_for": "YES only if she covered all four things we look for: work ethic; "
                       "professionalism (including dressing business professional); being a "
                       "good student (personal development every day); and a positive "
                       "attitude. Missing any = NO.",
        "pay": "YES only if she explained all three levels: the entry-level weekly paycheck "
               "(performance-based, the average, plus bonuses and commission), the salaried "
               "management role, and senior management. Missing a level = NO.",
        "schedule": "YES only if she said it's full time, in person / face to face with "
                    "customers, 40 hours a week, and some weekend hours. Skipped or partial = NO.",
        "commute": "YES only if she asked whether getting to the office is a commute they can "
                   "commit to EVERY DAY. Asking only about getting to the 2nd interview = NO.",
        "check_ins": _check_ins_rule(True),
        "start_date": "YES only if, before wrapping up, she asked the applicants how soon they "
                      "could start and went around so each one answered. Missing anyone = NO.",
        "wrap_up": "YES only if she said ALL of these: if selected, a call today before 5pm to "
                   "schedule the one-on-one (2nd) interview; that they're aiming for tomorrow; "
                   "asked whether morning or afternoon works better; that it's at the office, "
                   "meeting a hiring manager and seeing the day-to-day; dress business "
                   "professional; bring a pen, a notebook and their questions; and \"if you "
                   "don't get a call we went a different direction\". Missing any = NO.",
    }
    rules = ("How to answer each item (strictly YES or NO; partly done = NO):\n"
             + "".join(f"- {k}: {rule[k]}\n" for k, _, _ in NEW_ITEMS)
             + "Applicants asking indirect questions still count (e.g. \"are we going to "
               "be on the field?\" = asking if it's door to door).\n")
    key_pieces = {
        "company": "a marketing and sales company, AT&T as a top client, and growing by "
                   "taking over whole departments for clients",
        "management": "promoting from within, the management training program starting at "
                      "entry level, and their own team within 6 to 8 months",
        "pay_entry": f"a weekly, performance-based paycheck with the {_money(o['entry'])} average",
        "pay_manager": f"the {_money(o['assistant'])} salary for the management role",
        "pay_senior": f"the {o['executive_short']}+ for senior management",
        "schedule": "full time, in person / face to face, 40 hours a week and some weekend hours",
        "commute": "where the office is, and asking if that commute works every day",
        "check_ins": "a check-in asking if this fits them, in any words (a reworded check-in "
                     "is never incorrect verbiage); and, once she explained the pay, one "
                     "asking if the pay works for them",
        "wrap_up": "the call today before 5pm to schedule the one-on-one, aiming for tomorrow, "
                   "asking morning or afternoon, at the office to meet a hiring manager and see "
                   "the day-to-day, business professional, pen + notebook + their questions, "
                   "and 'if you don't get a call we went a different direction'",
    }
    portion_keys = "\n".join(f"- {k}: {key_pieces[k]}" for k, _ in portions)
    whose = (f"This interview is for {office}'s office: the pay numbers are that office's "
             "own.\n\n" if office else "")
    system = f"""You audit 1st round group job interviews (Zoom) for a door-to-door sales company. The interviewer follows a script; you check the transcript against it for the hiring manager, who uses it to coach the interviewer.

This interviewer is testing a NEW script (below). Grade her ONLY against it -- it has no question round, it opens with a relationship-building chit-chat, and it saves the detailed questions for the one-on-one.

The interviewer is the speaker named in the request (the Zoom account name, e.g. "ARS ZOOM 12"). Everyone else is an applicant. Several interviewers can share one Zoom account, so put the interviewer's first name in interviewer_name as she introduces herself ("My name is ___, I'm one of the hiring managers"); leave it empty if she never says it -- never guess. The transcript is machine-made: names and numbers can be misheard, so judge by meaning, not exact words.

{whose}THE SCRIPT
{script}
{rules}
In items, answer every item as ONE string: YES or NO first, then " — " and a note of 1-3 sentences in plain English: what she actually said, as a quote with its timestamp (like @12:29), and -- when it falls short -- what the script says instead. If the item never came up, say so. Example: "NO — She asked where everyone is joining from @01:15 but never asked about the best job they've had." Then 2 or 3 short coaching points for the interviewer: most important first, what to fix and what to keep doing. Never coach on the wording of a check-in question: any check-in in her own words counts.

Then list in skipped_portions every script portion she did not say the way the script says it, by its key, with a kind. Each portion's KEY pieces:
{portion_keys}
Kinds:
- skipped: she never said it, or left out one of its KEY pieces.
- incorrect_verbiage: every KEY piece is there, but something else in the portion is wrong or left out -- a different number, time frame or title, or a detail of the script line dropped (e.g. "six months" for "6 to 8 months", "assistant manager" for "management"). Ordinary rephrasing that keeps every fact of the line is NOT incorrect verbiage: leave it off the list.
note = one short sentence: for skipped, what she said instead or that it never came up; for incorrect_verbiage, her exact words as a quote. Always with the timestamp. Empty list if she said every portion right.

Also list the applicants' questions on these topics, each with the interviewer's answer as said (quote + timestamp): door to door / field work, benefits, flexible schedule, is this a scam, hourly pay, working in a specific city. Leave the list empty if none came up.

Set recording_started to where the recording begins: at_start (it opens on her greeting or before it), during_intro (it opens in the middle of the intro), during_chit_chat (the intro is gone, it opens in the chit-chat), or later. The parts it never caught are not counted; still answer them from what you hear.

Plain, simple words -- the readers are not technical.

If the recording is not a 1st round interview (empty, a test, a different kind of meeting, or it stops before the interview really starts), set is_interview to false and explain in not_interview_reason."""
    return {"portions": portions, "script": script, "rules": rules,
            "key_pieces": key_pieces, "system": system, "na": set()}


NEW_SCHEMA = json.loads(json.dumps(SCHEMA))
NEW_SCHEMA["required"] = SCHEMA["required"] + ["recording_started"]
NEW_SCHEMA["properties"]["recording_started"] = {"type": "string", "enum": STARTS}
# Each item is ONE string here ("YES — note" / "NO — note"), turned back into
# {happened, note} by _from_lines(): 19 nested {happened, note} objects made the
# API reject the schema ("compiled grammar is too large", 2026-12-14, like the
# portions on 2026-09-30).
NEW_SCHEMA["properties"]["items"] = {
    "type": "object", "additionalProperties": False,
    "required": [k for k, _, _ in NEW_ITEMS],
    "properties": {k: {"type": "string"} for k, _, _ in NEW_ITEMS}}
NEW_SCHEMA["properties"]["skipped_portions"]["items"]["properties"]["portion"]["enum"] = \
    [k for k, _ in build_new()["portions"]]


_YES_NO = re.compile(r"^\W*(YES|NO)\b\W*", re.I)


def _from_lines(items: Dict) -> Dict:
    """{key: "YES — she said ... @3:10"} -> {key: {"happened": True, "note": ...}}."""
    out = {}
    for k, v in (items or {}).items():
        if isinstance(v, dict):                # already the usual shape
            out[k] = v
            continue
        m = _YES_NO.match(v or "")
        if not m:
            raise RuntimeError(f"item {k} didn't start with YES or NO: {str(v)[:60]!r}")
        out[k] = {"happened": m.group(1).upper() == "YES", "note": (v or "")[m.end():].strip()}
    return out


def is_new(result: Dict) -> bool:
    return (result or {}).get("script") == NEW


def items_for(result: Dict) -> List[tuple]:
    """The scorecard this result was graded on."""
    return NEW_ITEMS if is_new(result) else ITEMS


def build_for(result: Dict) -> Dict:
    """build() / build_new() for the script and office this result was graded on."""
    office = (result or {}).get("script_office") or ""
    return build_new(office) if is_new(result) else build(office)


def script_for(name: str) -> str:
    """NEW for an interviewer testing the new script, else '' (the office's)."""
    first = (name or "").split()[0].strip(" .,").title() if (name or "").split() else ""
    return NEW if first in NEW_SCRIPT_FOR else ""


_MY_NAME = re.compile(r"\bmy name(?: is|'s)\s+([A-Za-z]+)", re.I)


def named_in(transcript: str, head: int = 8000) -> str:
    """The first name the interviewer gives in her intro ("My name is
    Valentina"), or ''. A guess before grading, checked after it."""
    m = _MY_NAME.search(transcript[:head])
    return m.group(1).title() if m else ""


def _late_start_na(result: Dict) -> set:
    """New-script parts a late-starting recording never caught (not counted)."""
    at = result.get("recording_started") or "at_start"
    return {"during_intro": {"intro"}, "during_chit_chat": {"intro", "chit_chat"},
            "later": {"intro", "chit_chat"}}.get(at, set())


def score(result: Dict) -> Dict:
    """Count the score from the model's answers -> {score, passed, red_hit,
    musts_done, verbiage, missed: [keys that lost points]}."""
    items = result.get("items") or {}
    na = set(build_for(result)["na"])
    if is_new(result):
        na |= _late_start_na(result)
    counted = [(k, q, kind) for k, q, kind in items_for(result)
               if k not in na and not (k in ADDED and k not in items)]
    passed, red_hit, musts_done, missed = 0, 0, 0, []
    for key, _, kind in counted:
        happened = bool((items.get(key) or {}).get("happened"))
        ok = (not happened) if kind == "red" else happened
        if kind == "red" and happened:
            red_hit += 1
        if kind == "must" and happened:
            musts_done += 1
        if ok:
            passed += 1
        else:
            missed.append(key)
    wrong_words = len(verbiage(result))
    pts = max(0.0, passed - VERBIAGE_COST * wrong_words)
    # items the office's script leaves for the 2nd round aren't counted either way
    return {"score": round(100 * pts / len(counted)), "passed": passed,
            "red_hit": red_hit, "musts_done": musts_done, "verbiage": wrong_words,
            "missed": missed, "na": sorted(na), "counted": [k for k, _, _ in counted],
            "script": result.get("script") or "",
            "n_red": sum(kind == "red" for _, _, kind in counted),
            "n_must": sum(kind == "must" for _, _, kind in counted)}


def _gaps(result: Dict, kind: str) -> List[tuple]:
    """[(key, script line, note)] for the portions of that kind, in script
    order (a portion named twice counts once, skipped wins). A result graded
    before portions existed has none; one graded before verbiage existed has
    only skips."""
    got: Dict[str, tuple] = {}
    for g in result.get("skipped_portions") or []:
        k, gk = g.get("portion"), g.get("kind") or "skipped"
        if k not in got or gk == "skipped":
            got[k] = (gk, g.get("note") or "")
    portions = build_for(result)["portions"]
    return [(k, line, got[k][1]) for k, line in portions
            if k in got and got[k][0] == kind]


def skipped(result: Dict) -> List[tuple]:
    return _gaps(result, "skipped")


def verbiage(result: Dict) -> List[tuple]:
    """Portions said in full but in the wrong words -- each costs half an item."""
    return _gaps(result, "incorrect_verbiage")


def grade(transcript: str, *, interviewer_speaker: str, owner: str = "",
          client=None, script: str = "") -> Dict:
    """Ask the model; returns the parsed JSON answer (see SCHEMA) plus
    script_office = whose script it was graded on ('' = the default one),
    and script = NEW when it was graded on the new script (Valentina's test)."""
    import anthropic
    client = client or _client()
    asked = ask(transcript, interviewer_speaker=interviewer_speaker, owner=owner, script=script)
    system, messages = asked["system"], asked["messages"]
    body = {"output_config": asked["output_config"]}
    # Passed as extra_body so an older SDK on the runner (Python 3.9) still
    # sends them. On a refusal the API re-runs it on a fallback model.
    try:
        resp = client.messages.create(
            model=MODEL, max_tokens=16000, system=system, messages=messages,
            extra_headers={"anthropic-beta": "server-side-fallback-2026-07-01"},
            extra_body={**body, "fallbacks": "default"})
    except anthropic.BadRequestError:
        # the fallback option is the only optional piece -- try once without it
        resp = client.messages.create(model=MODEL, max_tokens=16000, system=system,
                                      messages=messages, extra_body=body)
    return answer(resp, owner=owner, script=script)


def _client():
    import anthropic
    from automations.brand_audit import credentials
    return credentials.anthropic_client()


def ask(transcript: str, *, interviewer_speaker: str, owner: str = "", script: str = "") -> Dict:
    """The request itself: the same one whether it goes now or in a batch."""
    office = office_for(owner)
    new = script == NEW
    # Same words as a plain string; the cache marker only lets the ~190
    # grades a day (6 at a time) re-use the fixed rules at a fraction of the
    # price instead of paying full price for them on every call.
    return {"model": MODEL, "max_tokens": 16000,
            "system": [{"type": "text", "text": (build_new(office) if new else build(office))["system"],
                        "cache_control": {"type": "ephemeral"}}],
            # medium, not high (Megan 2026-12-19): side by side on 20 interviews
            # it gave the same red flags and must-dos as a fresh high run on
            # every one, for ~10% less.
            "output_config": {"effort": "medium", "format": {
                "type": "json_schema", "schema": NEW_SCHEMA if new else SCHEMA}},
            "messages": [{"role": "user", "content":
                          f"Interviewer's speaker name: {interviewer_speaker}\n\nTRANSCRIPT\n{transcript}"}]}


def batch_send(asks: Dict[str, Dict], client=None) -> str:
    """{id: ask()} -> the batch's id. Same model and same request at half the
    price; the answer comes when it comes (mostly under an hour, 24 h at most)."""
    return (client or _client()).messages.batches.create(
        requests=[{"custom_id": k, "params": v} for k, v in asks.items()]).id


def batch_read(batch_id: str, until: float, client=None, every: int = 60):
    """{id: the model's message, or None if that one failed}; None = the batch
    isn't done by `until` (time.time())."""
    import time
    client = client or _client()
    while client.messages.batches.retrieve(batch_id).processing_status != "ended":
        if time.time() + every >= until:
            return None
        time.sleep(every)
    return {r.custom_id: r.result.message if r.result.type == "succeeded" else None
            for r in client.messages.batches.results(batch_id)}


def batch_stop(batch_id: str, client=None) -> None:
    """Cancel it: what isn't done yet is never billed, what is can still be read."""
    (client or _client()).messages.batches.cancel(batch_id)


def answer(resp, *, owner: str = "", script: str = "") -> Dict:
    """The model's message -> the grade (see grade)."""
    office, new = office_for(owner), script == NEW
    if resp.stop_reason == "refusal":
        raise RuntimeError("the model declined to grade this transcript")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("the grade was cut off (max_tokens)")
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    result = json.loads(text)
    result["script_office"] = office
    if new:
        result["items"] = _from_lines(result.get("items"))
        result["script"] = NEW
    return result


def grade_checked(transcript: str, *, interviewer_speaker: str, owner: str = "",
                  known: str = "", who=None, client=None, first: Optional[Dict] = None) -> Dict:
    """grade() on the right script for whoever ran the interview. Before
    grading, the interviewer is `known` (a one-person Zoom) or the name she
    gives in her intro; after it, who(result) says whose interview it really
    was. When those disagree on the script (Valentina's new one vs everyone's),
    it is graded once more on the right one. first = that first grade when a
    batch already did it."""
    script = script_for(known or named_in(transcript))
    result = first or grade(transcript, interviewer_speaker=interviewer_speaker, owner=owner,
                   client=client, script=script)
    if who is None or not result.get("is_interview", True):
        return result
    want = script_for(who(result))
    if want != script:
        result = grade(transcript, interviewer_speaker=interviewer_speaker, owner=owner,
                       client=client, script=want)
    return result


def questions() -> List[str]:
    return [q for _, q, _ in ITEMS]
