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
Daily Update tab, last 14 days) + the Lucy ECO list
(icd_sales_board/lucyeco-published.json, 2026-12-01): Vincent Dodson is the
only office filling it by hand with LucyECO "Not on". Drew Tepper, Kash,
Rashad and Aya are LucyECO "Active" -> Megan's (Drew was here until Eve
caught it 2026-12-10). Altura stopped filling 11/27; Maria's sheet is shared
with no one we can read.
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
    # Hasan Salame (Ascend Elite, Waco). Tab is there, never used as of
    # 2026-12-10 -> sleeps until someone types in it. 2nd rounds live in
    # Raf's funnel 24279 (#24279-hasans-funnel); his own 24337 has no
    # access yet -- switch here when the team moves over. Admin unknown.
    "hasan": Office(key="hasan", owner="Hasan Salame", appstream_id="24279",
                    owner_slack="U09DS6TJETF",
                    sheet="1r1fVjWy1PI7CjRFKXSErI_hh9-fX_rekF0XswgYLhdo"),
    # Algemar Kennel (Fiber). Own AppStream 24362 (Eve 2026-12-10); 2nd
    # rounds start 12/15, tab unused until then -> sleeps. Admin unknown.
    "algemar": Office(key="algemar", owner="Algemar Kennel",
                      appstream_id="24362", owner_slack="U09MXMU76MB",
                      sheet="1qzYa9pj_QvDQvVQwZQx3o8xN8dMZrZFgRqMZlj5uDro"),
    # Salik Mallick (Elite Prime, Houston). AppStream 21328 (Eve
    # 2026-12-10). Sheet "All In One - Hammad/Salik" (LEAD REP column).
    # Tab unused as of 2026-12-10 -> sleeps. Admin unknown.
    "salik": Office(key="salik", owner="Salik Mallick", appstream_id="21328",
                    owner_slack="U048NEC1S3Y",
                    sheet="1-VoNbIdE36Q3SuPFA3nmI9kGVutLpHRA8a46mhJAamI"),
    # Nii Tagoe (Next Horizon Group). AppStream 23275 (office-mapping.json).
    # "All In One - Nii-Teiko Tagoe" (untouched since 7/13, so a modified-
    # since search misses it) already has a Daily Update tab, never used ->
    # sleeps. Slack "Nii" U0B7063T771 (niitagoe4@gmail.com). Admin unknown.
    "nii": Office(key="nii", owner="Nii Tagoe", appstream_id="23275",
                  owner_slack="U0B7063T771",
                  sheet="1jNUIFvjpW4qDdlo_aE-e9zvLxVQbIUx_-aXeMk4m3U8"),
}


def office(key: str) -> Optional[Office]:
    return OFFICES.get((key or "").strip().lower())
