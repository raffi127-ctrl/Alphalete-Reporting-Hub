"""Daily Update auditor — offices with a trained admin and NO Lucy Eco.

WHY (Slack thread "Daily Update auditor", 2026-12-07 / 12-09):
  Maud: "do we have an auditor for the Daily Update yet for owners?"
  Megan: "I'm working on this - it's part of LucyECO Onboarding."
  Raf: "We should get one for the admins that we've trained please."
  Megan: "he wants it working for those that don't have eco as well"
  Raf: "we don't have to have it slow anything down. We can have it do it
        during the night if you want."

So: Eco offices stay with Megan's build. This one covers the offices whose
Daily Update a trained admin fills BY HAND and that have no Eco machine.

Which offices (Eve 2026-12-09, from a scan of every "All In One" workbook's
Daily Update tab, last 14 days): Drew Tepper (NDS) and Vincent Dodson were
the two being filled almost daily without Eco. Kash, Rashad and Aya were
also active but are Fiber Eco offices -> Megan's.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

# Eve 2026-12-10: the alert goes to the OWNER + the office's ADMIN (the person
# who types the Daily Update), in a group DM that always has Eve in it
# (feedback: every Lucy DM to an owner/team member includes Evelyn).
EVE = "U088E2KJEV8"
EVE_SELF_DM = "D087ZGE2B0F"   # tests go here only


@dataclass(frozen=True)
class Office:
    key: str
    owner: str
    appstream_id: str     # ApplicantStream office the 2nd rounds live in
    sheet: str            # the owner's All In One workbook
    tab: str = "Daily Update"
    tz: str = "America/Chicago"
    # False = this office only types people who SHOWED (no NO SHOW rows at
    # all), so an AppStream no-show missing from the sheet is not a mistake.
    logs_no_shows: bool = True
    owner_slack: str = ""
    # Slack IDs of the admin(s) who fill this sheet. Empty = not known yet:
    # the alert goes to the owner + Eve until it is filled in.
    admins: Tuple[str, ...] = ()


OFFICES: Dict[str, Office] = {
    # Drew Tepper (NDS, Orlando). AppStream 22583 = his recruiting channel
    # #drew-tepper-recruiting-22583. Sheet: "All In One - Drew NDS". Column A
    # of his Daily Update has NO header (the dates are there all the same),
    # and he keeps a LEAD REP column and no Email column.
    "drew": Office(key="drew", owner="Drew Tepper", appstream_id="22583",
                   owner_slack="U089H518M40",
                   sheet="1Dfpu32rR4fvLp88zUZPw5UeFCVQnp1XI7-pNprmvPag",
                   tz="America/New_York",
                   # 0 'NO SHOW' rows in ~2,000 (scan 2026-12-09): his
                   # admin only types people who showed.
                   logs_no_shows=False),
                   # admins: unknown as of 2026-12-10 -> Drew + Eve.
    # Vincent Dodson (Fiber). His own AppStream 24332 since WE 11/29 (before
    # that he recruited in Raf's "Vincent's Funnel" 24290). Sheet: "All In
    # One - Vincent Dodson"; Daily Update = Omar's header ('Follow Up Status'
    # holds the status) plus Email.
    "vincent": Office(key="vincent", owner="Vincent Dodson",
                      appstream_id="24332", owner_slack="U09K1SXDZK2",
                      sheet="1SEJ3qipEEqbPekLlPFHurSBaCR3FC3_L2d-ir2MBVjQ",
                      # Serita Dodson (Vincent's wife/admin),
                      # seritadodson517@gmail.com.
                      admins=("U0CKSM4E5Q8",)),
}


def office(key: str) -> Optional[Office]:
    return OFFICES.get((key or "").strip().lower())
