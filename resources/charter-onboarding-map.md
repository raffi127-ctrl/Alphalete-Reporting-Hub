# Charter D2D onboarding in OwnerVille vs RES-AT&T

Mapped 2026-11-30 with Megan, read off Raf's OwnerVille (Alphalete 11280),
Onboard → View Progress. Campaign dropdown: **Charter Communications D2D - SCI**
(`bid=316`). RES-AT&T is `bid=19`. Water – Primo / RSW B2B is `bid=242`.

## Steps side by side

| Step | RES-AT&T | Charter D2D - SCI |
|---|---|---|
| Login Created | yes | **no** |
| Digi docs bundle | "Onboarding Documents" | **"4B Compliance"** (same signed bundle; reads "Digital doc signed on …"). Same Generate Document steps (Base → Door to Door- General 1) but the commission box is **Telecom D2D- Commission Grid**, not the AT&T one (Megan 11/30). Charter rejects an owner submit without it. |
| Background Check | yes | yes ("Background Check Started on …") |
| Drug Test | yes | **no** |
| Training | 6 AT&T courses (FTC, Protective Advantage, Broadband Facts, CPNI, Compliance, Consent Decree) | **2 courses, in PowerLearn:** "Charter Communications – D2D" + "Data Security and Integrity Training" |
| Upload Documents | Photo only | **8 rows** (see below) |
| Phone Verify | no | **yes** |
| Email Verify | no | **yes** |
| AT&T UID Request | yes | **no** |
| Service | yes | **no** |
| Supplement | sometimes | **no** |
| Owner Submit | checkbox `#owner_submit_val`, label "Submit" | **same checkbox**; its label reads "Resubmit" after a rejection |
| Badge | yes | yes (IDs look like `CRERH0001`) |
| SARA Plus | yes | **no** |

Progress % on Charter = finished steps out of 9 (Basil: 6 of 9 = 66%).

## Upload Documents on Charter

| # | Document | Type | Required | Where it comes from |
|---|---|---|---|---|
| 1 | Photo | JPEG/image | **Yes** | Headshot from the weekly headshot Slack thread (the same thread AT&T uses) |
| 2 | Background Check | PDF/doc/image | **Yes** | Sterling Client Hub → Order Search → the passed background check → **Download** (see below) |
| 3 | Government ID | JPEG/image | **Yes** | The rep's email to reception (alphaletereception@gmail.com) |
| 4 | Proof of SSN | PDF/doc/image | Optional | (some reps email their SS card to reception too) |
| 5 | Non Driving Form | PDF/doc/image | Optional | none |
| 6 | Proof of Employment Eligibility | PDF/doc/image | Optional | none |
| 7 | NY Certificate | PDF/doc/image | Optional | none |
| 8 | Privacy Notice | PDF/doc/image | **Yes** | **The rep signs it.** It shows "Waiting for signature", so we never upload it. |

The View Progress cell shows one pill per document: green = on file, red =
required and missing, grey = optional and empty.

## Click path (Megan, 2026-11-30)

1. Pick **Charter Communications D2D - SCI** in the campaign dropdown and search the rep.
   - If they're not on it, **Add Sales Rep** on Charter (same as the AT&T add in `digi_docs`).
2. **Edit** → "<Name> - Set Status" window.
3. Click **Upload Documents** to expand it.
4. On the document's row, click **Upload**. The file picker opens right away. Choose the file, then **Open**.
   - In the page this is a hidden `input.uploadDocBtn[type=file]` on every row, so code sets the file without the OS picker (as `headshots/ov_upload.py` does for Photo).
   - When it's done, the row's action changes to "Uploaded" with a "Remove" link next to it.
5. **Save Changes**.
6. When every step except Badge is green, the Owner Submit checkbox can be ticked. Tick it, then **Save Changes**, the same way as AT&T.
   - Until then the section reads "In order to submit for review, all other steps must be completed."
   - Steps that must be green first: 4B Compliance, Background Check, Upload Documents, Phone Verify, Email Verify, Charter Communications – D2D, Data Security and Integrity Training.

## Getting the background check report from Sterling (mapped 2026-11-30)

Use Sterling's **Client Hub**, `sterlingcheck.app/dashboard`. The old
`secure.sterlingdirect.com` order screen only has Consent / Workflow files.
To get to Client Hub, click the banner "Click Here to access Client Hub" after
the usual sign-in at `auth.sterlingcheck.app`.

1. Left side, **Order Search** box: type "First Last" and press Enter.
   - The ID/Candidate filters on the Dashboard grid only cover open orders. Order Search also finds archived ones.
2. Pick the row that is the **background check**:
   - Status "Archived Order" or "Completed", with Result **Pass**.
   - Skip the "Archived/Expired Invite" rows. Those are the invites.
   - Skip "Drug Screen – 4 Panel" orders. That's a different order.
     (Yashica Brown's only Completed order in the default list was her drug screen.)
3. A side panel opens. The **Services** tab lists what's in the Consumer Report:
   Locator Select, Extended Global Sanctions, County Court Search, DOJ Sex Offender, SSN Trace, Client Matrix Application, Enhanced Nationwide Criminal Search.
   **Gate (Megan 11/30): the header at the top of the panel has to say
   "Order Result: Passed"** before the report goes up.
   - Nicholas Garcia: "Order Status: Complete (Archived)", "Order Result: Passed".
   - Anything else is not uploaded, and Owner Submit stays shut: Failed, Consider, Review, Pending, a drug screen's "Clear", or no result yet. Megan: "nothing pending or failed as that wouldn't be correct".
4. Click **Download**: the right-hand rail, 2nd icon. **Confirmed 11/30** on Nicholas Garcia:
   - The file lands in Downloads **30-60 seconds later**. Nothing shows on the page while you wait, so wait for the file.
   - Name: `<Last>_<First>_Report.pdf` (`Garcia_Nicholas_Report.pdf`). About 250 KB, 10 pages.
   - It's the "Confidential Background Screening Report", the full report with every search.
   - Page 1 itself says `Order Result:PASSED` and `Screening Package` **Sterling - Elite**.
     Code should read both off the PDF before uploading: Passed + Elite.
     The drug screen's PDF has the same layout but reads `Drug Screen – 4 Panel` / `Order Result:CLEAR`, so that check catches the wrong order too.
5. Upload that PDF to the OwnerVille **Background Check** row → Save Changes.

## First real run (2026-11-30, by hand in Megan's Chrome)

There were 16 Charter reps on `D2D OBCL 11.30` (classrooms Tiffani, MJ, Bas). All 16 were already on the Charter campaign in OwnerVille.
- **Bas's 5 already had Background Check uploaded.** The team did those by hand.
- **9 uploaded by Claude:** Rayner Ramirez Delgado, Andre Lougmani, Trenton Siterlet, Daniel Frie, Charlie Cabrera, Keiri Diaz, Stephanie Romero, Hailey Benton, Katelin Harvey.
  - Every report was checked first: PASSED + Sterling - Elite + right name.
  - Re-read afterwards: all 9 pills green.
- **Not uploaded (2):** Maliak Garcia and Madysen Drew. The OBCL BG Status says "Sent".

Learned along the way:
- **Sterling: keep the order panel open until the file lands.**
  - Closing it 2s after clicking Download killed Rayner's first download, and Sterling showed "Sorry, an error occurred".
  - Use the rail's Download button. One click on the wrong spot did nothing.
- **Sterling: a rep can have 2 passed orders.** Katelin Harvey has 11/11 and 11/27. Take the newest Sterling - Elite one.
- **OwnerVille table search:** search by **last name**. "Stephanie Romero" found nothing; "Romero" found her.
- **OwnerVille upload:** each row's hidden `input.uploadDocBtn` takes the file directly, with no file picker.
  - The row then shows "Uploaded" + "Remove".
  - Then click Save Changes. The window closes and the pill turns green.
- **The OBCL BG Status column comes from Sterling's emails** (`bg_check_sync`: Taken - Pending / Review / Passed / Failed / Unperformable). So it's the first filter: only "Passed" rows go to Sterling at all.

## Government ID from reception: what's actually there (checked 2026-11-30, ~7pm)

- Searched reception's whole mailbox, including spam and trash, back to 11/15. Searched each rep's own email address and their name.
  - **Only Stephanie Romero had sent anything.** Her one attachment is a **Social Security card, not a photo ID**, so it doesn't go on the Government ID row.
  - The other 9 (Rayner, Andre, Trenton, Daniel, Charlie, Maliak, Madysen, Hailey, Katelin) had sent nothing. Their only mail in that box is Sterling's notices and our welcome email.
- **What a batch looks like**, from 11/23 at about 6pm:
  - `ralyssa635@gmail.com` sent one email per person, subject "<Name> IDs".
  - Each has one CamScanner **PDF** that can hold more than one document (ID plus SS card).
  - So a batch needs each page looked at to pick the **photo ID**: driver's license, state ID or passport. Never the SS card or birth certificate.
- Reps who send their own use any subject ("Form of id", "<Name> documents", "Social Security", blank) and send phone photos (JPEG/PNG/HEIC). Some attach 2-3 images in one email.

**Update, same night: the batches are CamScanner LINKS, not attachments.**
- Two emails reached reception with no attachment, just a `link.camscanner.com/...` link:
  - Alisson's "IDS 11-30-26.pdf" at 5:37pm (26 pages)
  - Megan's "CamScanner 11-30-26 11.58.pdf" at 6:14pm (34 pages)
  - Search reception for `camscanner`, never just `has:attachment`.
- Open the link, then **Download → PDF**. That gives a multi-page PDF, one or more people per page.
  - Some pages hold the SS card AND the license.
  - Crop to just the photo ID (driver's license, state ID, or passport). Turn sideways scans upright.
  - Upload it to the **Government ID** row (row 3, "JPEG or Image").
- 11/30 result:
  - A teammate did Rayner, Andre, Trenton and Daniel by hand while this was running. Re-check the row right before each upload.
  - Claude did Charlie, Stephanie, Hailey, Katelin, Maliak and Madysen.
  - All 16 Spectrum reps' Government ID went green.
- Then ticked `D2D OBCL 11.30`'s Spectrum columns from OwnerVille: 115 boxes, ticks only, before-values in `output/obcl-spectrum-ticks-*.json`.

**Later the same night (Megan's asks):**
- **Green/red like AT&T.** 4 conditional-format rules on `D2D OBCL 11.30`, Spectrum rows only (`$G="Spectrum"`):
  - Columns Q and S:AA show green `#D9EAD3` with a green check when TRUE, red `#F4CCCC` with a red check when FALSE.
  - AT&T rows still get the sweep's static paint.
- **Final Status → "Owner submitted"** once a Spectrum rep's Owner Submit is ticked (Charter "Review in Progress"/"Approved"). Only from Showed Up To CR / blank / Pending on OV / Needs BlueInk / Waiting on BGC.
- **Headshot on Charter:** the Slack headshot bot uploads to RES-AT&T only. To copy it over:
  1. Open the rep's RES-AT&T Set Status; the Photo row's "Uploaded" link returns the PNG itself.
  2. Fetch it in the page.
  3. Put it on the Charter Photo row's `input.uploadDocBtn`, then Save Changes.
  - Done 11/30 for Hailey and Katelin. A teammate did Madysen. Stephanie has no headshot anywhere yet.
- **Switching a rep to Spectrum** (Maibeth Labanino, 11/30):
  1. On Charter: Add Sales Rep → pick the name → Add. She came over with her 4B doc and photo already green.
  2. Upload ID (cropped from the batch) and her Sterling report.
  - Her OBCL Owner Submit tick and "Owner submitted" are from her AT&T submit. Charter still needs its own.

## Automation, from 11/30 night

- **Digi Docs reads the OBCL Campaign column**, per person (`digi_docs/config.campaign_kind`):
  - AT&T: added to RES-AT&T and sent the bundle, as before.
  - Spectrum: added under the Charter campaign, no bundle (Megan: "charter doesn't get digi docs").
  - Blank or anything else: held out of both passes and named in the channel. Once someone picks a campaign, the next tick picks the person up.
  - A chart with no Campaign column is all AT&T, as before.
- **Owner Submit for Spectrum.** The OBCL sweep's `--submit` pass now also:
  1. Reads the Charter campaign.
  2. Judges each rep on Charter's own checklist (`ov_table.charter_ready`; `owner_submit.CHARTER_REQUIRED`).
  3. Presses only when every step but Badge is green AND the OBCL BG Status says Passed.
  - "Rejected" is refused with the campaign's note and left for a person.
  - Gate: `config.CHARTER_OWNER_SUBMIT_LIVE`. It started False (dry walk).
  - 11/30 by hand: Jeny, Donnell, Alexis, Cesar, Anna and Maddock submitted. All read "Review In Progress".
- **JD's class switched to Spectrum on 11/30.**
  - All 15 got photo + ID.
  - The 12 with Passed got their Sterling report.
  - Proc Sanders (Taken - Pending), Jonathan Gomez and Anthony Johnson (Sent) are still waiting on Sterling.

## Things AT&T never showed us

- **Charter can REJECT a submit.** Yashica Brown (11/25 class) has Owner Submit
  "Rejected" with *"Resubmit Note: Telecom D2D – Commission Grid compliance
  document required"*. Her row reads 77%. A rejected person must go to a person
  with the note. Code must never resubmit on its own.
- Phone Verify and Email Verify are steps we don't drive. The rep does them
  (verify SMS and email).
- On 11/30 the View Progress page showed 24 Charter reps: 13 Approved, 1 Rejected and 10 not submitted (83 on the roster over the last 3 weeks).

## What has to change in code

| Piece | Today | Charter |
|---|---|---|
| Add to campaign (`digi_docs`) | always RES-AT&T (`config.ADD_CAMPAIGN`) | rep in a Charter classroom → Charter |
| Headshot upload (`headshots/ov_upload.py`) | RES-AT&T only (`HEADSHOT_CAMPAIGN`), Photo row | Charter rep → Charter campaign, same Photo row |
| ID upload | none | new: reception email → "Government ID" row |
| BG check upload | none | new: Sterling report → "Background Check" row |
| Owner Submit (`obcl_ov_sweep/owner_submit.py`) | `REQUIRED` = AT&T sections | Charter list above; "Rejected" → hand to a person |
| OBCL sweep (`ov_table.py`) | Charter rows painted grey "doesn't apply" | read Charter's own columns |
| Who is Charter | `config.CHARTER_CLASSROOMS`, one week at a time | same (ask Megan each week which classrooms) |

## Two-campaign OBCL (live 2026-11-30)

Raf's workbook `1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4`. It was designed on the
"LUCY OBCL TEMP" tab, which no longer exists, and applied to **D2D OBCL 11.30**, the rolling
**D2D OBCL** stack, **OBCL - Funnel 2 (Tiff)** and **OBCL - Funnel 3 (Maria)**.
They were changed by inserting columns only; each tab was diffed before and after
(backups are in `output/obcl-backups/`, which hold personal info and stay out of git).

- **Header row of a current chart** (34 columns): # · 2ND Round Interviewer · Start Time · Name ·
  Last Name · Classroom · **Campaign** · Contact Added · Email · Phone · Location · Final
  Status · BG Status · Digi Docs · Onboarding Quizzes · Blue Ink · Headshot Photo · UID
  Request · 4B Compliance · ID Uploaded · BG Report Uploaded · Privacy Notice Signed · Phone
  Verify · Email Verify · Charter D2D Course · Data Security Course · Owner Submit · Logged
  into Telemapper · Logged into Skool · Logged into Slack · Upline Slack Made · In Saraplus ·
  Added to APEX · Friday Confirmation.
- **"BG Status" is the header now, by choice** (Megan: "I want the headers to just match
  including the shortened BG status one"). `obcl_charts` gives it to readers asking for
  "BG Status : Last Checked", and the Saturday roll call accepts it too.
- **The funnel tabs keep "Trainer"** where 11.30 has "Start Time", because those cells hold trainer names.
- **Campaign** (column G) is a dropdown: Spectrum or AT&T. Spectrum shows hunter green, AT&T shows blue.
- **Spectrum-only columns** (S–Z, hunter green headers): 4B Compliance (Charter's own signed digital doc), ID Uploaded, BG Report Uploaded,
  Privacy Notice Signed, Phone Verify, Email Verify, Charter D2D Course,
  Data Security Course.
- **AT&T-only columns** (blue headers): Digi Docs (the AT&T bundle; Megan 11/30 "digi docs I think is only at&t"), Onboarding Quizzes, UID Request, In Saraplus.
- **Both campaigns** (gold headers, #F1C232; Megan confirmed 11/30 that Telemapper and Blue Ink apply to Spectrum too): Blue Ink, Headshot Photo,
  Owner Submit, Logged into Telemapper, Skool, Slack, Upline Slack Made, Added
  to APEX, Friday Confirmation.
- **Steps that don't apply:** conditional formatting paints them solid dark grey (#666666),
  with the checkbox drawn in that same grey so it can't be seen.
- **Who is Spectrum:** the row's Campaign cell (`sweep._charter`). The hand-kept
  `CHARTER_CLASSROOMS` list now only decides when Campaign is blank. On 11/30, Tiffani, Bas and MJ
  were Spectrum; upcoming charts are left blank for someone to pick.
- **The hourly OBCL text** (`snapshot.py`) sends one ✅ line per campaign, and one picture per
  group and campaign, each showing only that campaign's boxes.

## OBCL: one "Digi Doc / 4 B" column (2026-11-30)

Megan: "Digi docs and 4B are the same thing". The OBCL's "Digi Docs" and
"4B Compliance" columns were merged into one "Digi Doc / 4 B" column on D2D OBCL
11.30, the rolling D2D OBCL tab, and both Funnel tabs. The merge kept every tick
(4 Spectrum 4B ticks moved across; the dropped column held only unticked boxes),
and the diff against the backups showed 0 unexpected cells. Code still asks for
"Digi Docs" / "4B Compliance"; `shared/obcl_charts._alias_digi` answers both
names to the merged column. Raf's "LUCY OBCL TEMP" tab was not in the list and
still has the two separate columns.
