"""Which offices get the Daily Update, and where each one's goes.

Raf's Daily Update started as his alone (office 11280). Raf, 2026-10-26: roll
it out to other ICDs. Same ApplicantStream pages, same sheet layout, same
Slack thread — only these four things differ per office.

NOT LucyEco. ApplicantStream is read with Lucy's own 'Lucy Reports' login,
which already sees every org office (Daily EOD AppStream and Second Rounds
Tomorrow read them all daily). Going through each ICD's machine would mean an
AppStream login per office and their computer awake at 5pm, for nothing more.

Adding an office: one entry below. `sheet` stays "" until their live Daily
Update link is in — a run with no sheet still previews and can post to Slack,
but --write refuses. Their sheet must carry Raf's headers (layout.REQUIRED);
the first run against it fails loudly if it doesn't.

Raf's own scheduled run (5pm CT on Lucy 2, deploy/raf_daily_update.sh) reads
the "raf" entry through automations.raf_daily_update.run and does not move.
Every other office runs through automations.raf_daily_update.offices_run
(schedule id daily_update_offices), which names no machine, so a build/fix
rerun goes to the least-loaded Lucy (day_orchestrator/routing.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Tuple

#: #org-indeed-accounts — where every office's test posts go until its go.
TEST_CHANNEL = "C0BH637AM8F"


@dataclass(frozen=True)
class Office:
    key: str
    office_id: str             # ApplicantStream office id
    owner: str
    channel: str = ""          # the office's own recruiting channel
    sheet: str = ""            # their live Daily Update sheet ("" = no link yet)
    test_sheet: str = ""       # a copy to write while testing
    test_channel: str = TEST_CHANNEL
    # One fixed tab name ('Daily Update'), or "" for a tab per month the way
    # Raf's sheet has them ('October -2026').
    tab: str = ""
    # Who Lucy asks to tag a leader she can't: {name: Slack id}
    tag_helpers: Dict[str, str] = field(default_factory=dict)
    # Where the 5pm run posts (deploy/raf_daily_update.sh), shown on the Hub
    # card: True = the office's own `channel`, False = `test_channel`.
    posts_in_own_channel: bool = False
    # Non-empty = this office's Slack post is PAUSED, and the text says who
    # paused it and when. The run still pulls, fills the sheet and draws the
    # picture; only the post is held (run.py). Blank it to turn the post back on.
    post_paused: str = ""
    # TEXT-GROUP OFFICES (Megan 2026-12-17, for Cody: "if we only have his
    # general sales channel then the daily update should be sent to his text
    # group to be leaders only"). Non-empty = this office's Daily Update is
    # an iMessage to that approved group (text_group.py), NOT a Slack thread,
    # at `text_at` on the office's own clock. `text_live` False = the day's
    # text is shown to Megan in her DM instead, until she gives it its go.
    text_group: str = ""
    text_key: str = ""         # Office Channels row holding the group ("" = key)
    # Local trigger. Megan 2026-12-17: "move it to send at 6:30 pm local
    # time" (Cody asked ~4) -- the read starts then, the text lands minutes later.
    text_at: Tuple[int, int] = (18, 30)
    tz: str = "America/Chicago"
    text_live: bool = False


OFFICES: Dict[str, Office] = {
    "raf": Office(
        key="raf", office_id="11280", owner="Rafael Hidalgo",
        channel="C0AUAS88FGW",                   # #rafs-office-recruiting-11280
        sheet="1hMdhHAFjFX9QJnXkFzH216Ti6aPbrmiO8DjUU1gaTnw",
        test_sheet="1qFChT5PX2AU8Yu-0QmpZswV6zfhhi4u_72BWyiMPcZY",
        tag_helpers={"Aisha Ceron": "U083X5ZJWSH",
                     "Rafael Hidalgo": "U045Z8N0ZQC"},
        # Raf in #org-indeed-accounts, 2026-12-10, under that day's post:
        # "we can put a pause on this specific daily update post". Only HIS
        # post (the one in #org-indeed-accounts); the other offices still post.
        post_paused="Raf, 2026-12-10"),
    # SLACK POST ONLY (Megan 2026-10-26). His sheet is filled by
    # automations/omar_daily_update (Eve) — one writer per sheet — so no
    # `sheet` here: this entry only posts the Daily Update thread (picture +
    # leader tags) in his recruiting channel.
    "omar": Office(
        # AppStream 24153 was Raf's funnel, closed by eStream 2026-11-04 ("Cancel
        # Rafs funnel - 24153"); Omar's own office is 24232 (call list moved
        # 10/30). OwnerVille is still 24153 — that is a different system.
        key="omar", office_id="24232", owner="Omar Mohamad",
        # C0C6HKZ63EK (the 24153 room) was renamed #old-omar-dont-use on
        # 2026-11-06; his live room came with the 24232 move.
        channel="C0CEZ64FYM6",   # #24232-kalkan-marketing-inc-omar-mohamad
        posts_in_own_channel=True,   # Megan 2026-10-26: post in his channel
        tag_helpers={"Omar Mohamad": "U0C144X8SBD"}),   # not look-alike U0A0J2T9XKL
    # THE OTHER THREE 2R OWNERS (2026-11-19). The 6pm BOB nudge already runs
    # for all five offices on the `2R Contacts` roster; these three were the
    # ones with no Daily Update of their own, so the day they are nudged about
    # was never written up anywhere. Same report, same layout.
    #
    # NO `channel` AND NO `sheet` YET, on purpose. Every office before them
    # started by posting into #org-indeed-accounts and writing nothing
    # (posts_in_own_channel=False, sheet=""), so the first runs can be read
    # before they reach an owner's room -- Raf's own entry still carries its
    # test sheet for the same reason. Their live link and room go in when
    # Megan gives each office its go; --write refuses until `sheet` is set.
    "algemar": Office(
        # 24362 (his own AppStream) since 2026-12-24 (Eve). He recruited in
        # Raf's renamed funnel 23965 "Algemar Kennel El Paso" until the week
        # of 12/7. El Paso is MOUNTAIN, but the roster records
        # America/Chicago and that is what the nudge uses; the Daily Update
        # does not read a timezone, so the two cannot disagree here.
        key="algemar", office_id="24362", owner="Algemar Kennel",
        # Megan, 2026-12-02 (looking at the 12/1 post in her DM): "this post
        # should be going to Al's channel C0CFLK9MK4H". His go -- the first
        # of the three out of her DM.
        channel="C0CPJ333UQ7",   # #24362-algemar-kennel-24362 since 12/7 (was C0CFLK9MK4H) (Se7en Summit, El Paso)
        posts_in_own_channel=True,
        tag_helpers={"Algemar Kennel": "U09MXMU76MB"}),
    "cyrus": Office(
        # Reception from Maud (#l10-alphalete 2026-11-13); token authorized by
        # Eve the same day. Cyrus is the one of the three who already has an
        # ECO office (`cyrus`), so his Slack id comes from the owner list
        # rather than the roster, where his cell is blank.
        key="cyrus", office_id="22815", owner="Cyrus Wade",
        # Megan, 2026-12-02: "cy and vincent should go to their own channels".
        # Same room his 1st-round scorecards and ad photo threads use.
        channel="C0AUC4PAF2A",   # #cyrus-wade-office-recruiting-22815
        posts_in_own_channel=True,
        tag_helpers={"Cyrus Wade": "U06A1QA642X"}),
    "vincent": Office(
        # 24332 since 2026-12-11 (Megan: "yes, switch them"). He recruited in
        # Raf's "Vincent's Funnel" 24290 until ~11/29, then on his own 24332
        # (Raf 12/8: "we switched app streams"); 24290 has had no second
        # rounds since 11/28, while 24332 read 40 for the week of 11/29. The
        # 11/18 call ("24290 is Vincent's AppStream") was right THEN -- 24332
        # was still empty.
        key="vincent", office_id="24332", owner="Vincent Dodson",
        # Megan, 2026-12-02: "cy and vincent should go to their own channels".
        # His recruiting room since 11/23 (the old C0CDETE7Z61 is gone); same
        # one his 1st-round scorecards and ad photo threads use.
        channel="C0CGSERGH9T",   # #24332-relevant-specialized-connections-inc-vincent-dodson
        posts_in_own_channel=True,
        tag_helpers={"Vincent Dodson": "U09K1SXDZK2"}),
    # TEXT GROUP, NOT SLACK (2026-12-17). Cody asked in #aeon-sales 12/16:
    # "post the 2nd interview BoB results around 4pm ... the people who
    # accepts the position and their phone number in the leaders slack or in
    # the text chat". His only Slack room is #aeon-sales (the whole sales
    # floor), so Megan: his text group, leaders only. "ASC A-Players" = Cody,
    # Fancy, Ant -- the same group his 4 PM recruiting day text already goes
    # to from Lucy 1. Previews to Megan's DM until text_live.
    # LIVE 2026-12-17 -- Megan, off the 12/15 preview: "Yes, go live tonight".
    "cody": Office(
        key="cody", office_id="21151", owner="Cody Cannon",
        text_group="ASC A-Players", text_live=True),
}


def text_offices() -> Dict[str, Office]:
    """The offices whose Daily Update is a group text (text_group.py)."""
    return {k: o for k, o in OFFICES.items() if o.text_group}


def channel_for(office: Office, log=print) -> str:
    """Where this office's Daily Update goes: their own answer, else ours.

    THE OFFICE ANSWERS THIS NOW (Megan, 2026-11-22: "the channel they want
    their daily update posted in should also be asked on their enrollment
    form"). It used to be a line of Python per office in the table above --
    fine for five, and exactly why algemar, cyrus and vincent have posted
    into the holding room since 2026-11-19: nobody had asked them where
    their own room is, so nobody could fill the line in.

    WHERE IS NOT WHETHER. This never looks at `posts_in_own_channel` and
    never changes it. An office that answers the form has said where its
    Daily Update belongs; Megan still gives each office its go one at a
    time, and until she does the caller sends to the test channel regardless
    of what this returns.

    The answer in the sheet WINS over the hardcoded one, because it is the
    office's own and the table's value is our guess at it. A blank answer,
    an unreadable sheet or a value that is not a channel id all fall back to
    the table and SAY so -- losing an office's Daily Update over a sheet
    read would be worse than using a slightly stale room.
    """
    said = ""
    try:
        from automations.eco_onboarding import settings as ES
        from automations.icd_onboarding import office_steps as OS
        for row in OS._rows():
            if str(row.get(OS.COL_OFFICE, "")).strip().lower() == office.key:
                said = str(row.get(ES.COL_DAILY_CHANNEL, "") or "").strip()
                break
    except Exception as e:                                  # noqa: BLE001
        log("  (could not read the enrolment's Daily Update channel: %s — "
            "using the one in offices.py)" % type(e).__name__)
        return office.channel
    if not said:
        return office.channel
    from automations.shared.onboarding_ui import normalize_channel_id
    clean, trouble = normalize_channel_id(said)
    if not clean:
        log("  (the enrolment's Daily Update channel for %s is %r, which is "
            "not a channel id — using the one in offices.py)"
            % (office.key, said))
        return office.channel
    if clean != office.channel:
        log("  Daily Update channel %s, off this office's own enrolment"
            % clean)
    return clean


def get(key_or_id: str) -> Office:
    """An office by key ('raf') or ApplicantStream id ('11280'). An id that is
    not listed yet gives a bare office — enough for a dry-run preview of any
    org office, nothing to write to or post in."""
    k = str(key_or_id or "").strip()
    if k.lower() in OFFICES:
        return OFFICES[k.lower()]
    for o in OFFICES.values():
        if o.office_id == k:
            return o
    if k.isdigit():
        return Office(key=k, office_id=k, owner="")
    raise KeyError(f"unknown office {k!r} — known: {', '.join(OFFICES)} "
                   "(or pass an ApplicantStream office id to preview it)")
