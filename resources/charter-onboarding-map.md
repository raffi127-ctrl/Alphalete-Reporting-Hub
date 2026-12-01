# Charter D2D onboarding in OwnerVille vs RES-AT&T

Mapped 2026-11-30 with Megan, read off Raf's OwnerVille (Alphalete 11280),
Onboard → View Progress. Campaign dropdown: **Charter Communications D2D - SCI**
(`bid=316`). RES-AT&T is `bid=19`. Water – Primo / RSW B2B is `bid=242`.

## Steps side by side

| Step | RES-AT&T | Charter D2D - SCI |
|---|---|---|
| Login Created | yes | **no** |
| Digi docs bundle | "Onboarding Documents" | **"4B Compliance"** (same signed bundle; reads "Digital doc signed on …") |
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

## Two-campaign OBCL (built 2026-11-30, tab "LUCY OBCL TEMP")

Raf's workbook `1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4`, tab
**LUCY OBCL TEMP** (gid 48463234). This is not a "D2D OBCL <date>" tab, so no
automation reads it yet.

- **Campaign** (column H) is a dropdown: Spectrum or AT&T. Spectrum shows hunter green, AT&T shows blue.
- **Spectrum-only columns** (S–Z, hunter green headers): 4B Compliance (Charter's own signed digital doc), ID Uploaded, BG Report Uploaded,
  Privacy Notice Signed, Phone Verify, Email Verify, Charter D2D Course,
  Data Security Course.
- **AT&T-only columns** (blue headers): Digi Docs (the AT&T bundle; Megan 11/30 "digi docs I think is only at&t"), Onboarding Quizzes, UID Request, In Saraplus.
- **Both campaigns** (gold headers, #F1C232; Megan confirmed 11/30 that Telemapper and Blue Ink apply to Spectrum too): Blue Ink, Headshot Photo,
  Owner Submit, Logged into Telemapper, Skool, Slack, Upline Slack Made, Added
  to APEX, Friday Confirmation.
- **Steps that don't apply:** conditional formatting paints them solid dark grey (#666666),
  with the checkbox drawn in that same grey so it can't be seen.
- **Before this becomes the weekly tab:** header M was renamed to "BG Status".
  bg_check_sync and the sweep look for "BG Status : Last Checked", so put that name back.
  The OBCL sweep doesn't read Campaign or the Spectrum columns yet.
