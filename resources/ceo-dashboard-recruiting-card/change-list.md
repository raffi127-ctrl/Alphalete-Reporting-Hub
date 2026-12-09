<!-- Mock (proposed board): https://claude.ai/artifact/Pjo7S36EnFstcKy231RXWc -->
<!-- Dev handoff doc (sources + mapping): https://claude.ai/artifact/2SLGeXVoABQcwrAfCM4fyN -->

# CEO Dashboard → Recruiting: changes we'd want (for Adam, with the dev handoff doc)

Mock: https://claude.ai/artifact/Pjo7S36EnFstcKy231RXWc
What's live today (captured 12/2): `output/ceo-dashboard-recruiting-card-capture.md`

## 1. Structure

- **Keep it short.** Every section shows its headline; detail opens on click.
  The Overview is the tiles, the top 3 fixes, heads-ups and a small "Setup
  problems" box (red items only, links to Setup checks) instead of a second
  full list of health checks. Ratings by ad and the full ad table start closed.

- Merge the **Recruiting** and **Recruiting Card** tabs into one **Recruiting**
  tab with sub-tabs: Overview · Raise booking & show-up · Vitals · Ads & job
  boards · Bookers · Interviewers · Setup checks. Today it's one long scroll.
- Add an **Office** picker beside the week picker, for CEOs with several
  accounts (11280 / 11580 / 19833).
- The **week picker** should say "Week ending 11/28". Today it says "6 weeks
  ending 11/28" while the band below says "10/18 to 11/28".

## 2. Overview (new, first sub-tab)

- **Fix these first**: the top 3 actions, each opening to what was found, why
  and the fix. This is the grade card's #1 section, and it's missing today.
- A wrong-info item (wrong city, address or Zoom link) shows only what's
  wrong ("It says Irving, TX. This office is in Plano."), with no Why or
  Recommend lines. The fix is obvious.
- Every template item says whether that template is **switched on**. A
  template that isn't switched on is never a "fix first" item (11280's
  "1st Left Message – Call List" says Irving but isn't activated).
- **Heads up** notes in orange for things to know but not fix. For example, the
  job ad title says "Retail" (533 texts), or 52 1st rounds have no interviewer
  in Done By.
- **Health checks** list with a red/yellow/green dot each: address/Zoom/phone,
  texts that didn't arrive, AI texts, template wording, interview slots, AI vs
  recruiters.
- A red health check gets a solid red **"Big deal, fix now"** tag beside its
  name, so it isn't marked by a tiny dot alone.
- Header tiles are **last week only**, so label them that way ("Last week: Sun
  11/22 – Sat 11/28"). Today the band says "6 weeks, 10/18 to 11/28" right
  above them, so it reads as if the tiles are 6-week numbers. Keep "6 weeks"
  for the tables only.
- Header tiles: add **Booked same day as call list** and **Brought on board**.
  Each tile shows its change, ▲/▼ and colored, not just the number.

## 2b. Raise booking & show-up (new, second sub-tab; Raf's ask)

- Two cards: call-list booking (RTCL) and 1st round retention, each with last
  week's number and a 6-week sparkline.
- Under each, 3 topics shown the same way, always open: the topic, the
  office's numbers as bars (best green, problem red), and ONE plain Fix line.
  e.g. "Your bookers take twice as long as the AI. Call new applicants the day
  their resume gets sent to the call list."
- Wording rule: one plain sentence + one action, in ApplicantStream's own
  terms (bookers, "sent to the call list", 1st round, time slots).
- Texts topic carries a ready-to-send email to support@applicantstream.com
  (is our number approved / anything to improve delivery), same as Setup checks.
- "What gets people to show up" is merged in here (no separate tab); weekday
  and morning/afternoon findings dropped (no real difference).
- "Already done" (closed): only changes the owner can see in ApplicantStream,
  e.g. AI timing set to 60 / 60 / 60. Nothing from Aptel's internal screens.
- **Megan (2026-12-09): red and green on every office's topics.** Live on
  Aya's audit page (Raise booking & show-up tab):
  https://claude.ai/artifact/RCRDKyRWQB4w6eHztrTwrx
  - Time from call list to booked: number circle green when over 60% are
    booked the same day their resume is sent to the call list; 60% or less red.
  - Interview time slots: circle red when 90%+ of seats get booked (calendar
    full); anything less green.
  - Texts reaching applicants: circle green when over 90% arrive; 90% or
    less red.
  - Days from call list to the interview: circle stays navy; the same-day
    show-up number is highlighted green, the 2+ days out number red.
  - Who booked them (AI vs bookers): circle stays navy; if the two show-up
    rates are more than 15 points apart, highlight the higher green and the
    lower red, otherwise no color.
  - Time of the interview / Day of the interview: neutral, no color.
  - Circles: red #C0392B, green #58A55C (same as the Setup problems dots).
    Highlighted numbers, fill / text: green #DFF3E7 / #1F6B45, red
    #FBE3E4 / #8E1F17.

## 3. Vitals

- **Raf (2026-12-07): make it look like the Focus Report.** Owners already
  read that sheet every week, so the table should match it row for row.
  Built and live on Jenny's audit page (Vitals tab):
  https://claude.ai/artifact/JpoEXt1aTygdnz7Rtfbw7A
  - **Columns:** a gold **Goal** column first (#F2C94C), then a navy **WE
    SUNDAY** header (#16233A), then one column per week. The date is the
    Sunday after the week ends, like the sheet (12/6/26 = Sun 11/29 – Sat
    12/5). Drop the sparkline and the change pill.
  - **Last week stands out:** its header is tinted (#FBF1D9) with "last week"
    under the date, and its cells are tinted (#FDF8EC) with bold numbers.
  - **Rows, in the sheet's order and words:** APPS / PULL · Duplicate/Already
    Interviewed · Total Applies (= apps + duplicates) · Duplicate % ·
    Retention to Call list · 1ST BOOKED · 1ST SHOWED · 1st Retention ·
    Retention 1st showed Booked for 2nd · 2ND BOOKED · 2ND SHOWED · 2ND
    Retention · Job Offered · BOB · Job Offered Retention (BOB ÷ offered) ·
    BOB Conversion (BOB ÷ 2nd showed) · New Starts Scheduled · New Starts
    Showed · New Start Retention (showed ÷ scheduled).
  - **Colored label blocks** (Goal cell + name cell): the sheet's colors,
    softened, with darker text in the same color. Count rows are bold; rate
    rows have white labels in a lighter weight.

    | Block | Fill | Text |
    |---|---|---|
    | Apps (pink) | #F8D2DA | #6E1A30 |
    | 1st round (green) | #CDEFC9 | #1D5B22 |
    | 2nd round (blue) | #C9EBF4 | #0F4C5C |
    | Offer / BOB (purple) | #D9D6F8 | #332C8A |
    | New starts (orange) | #FFD8BA | #8A3A00 |

  - **Navy line (2px, #16233A)** above each block, so 19 rows read as 5
    blocks. Inside a block, thin cream row lines only, and one line between
    the names and the weeks. Rounded table corners; the row lights up on hover.
  - **Rate cells colored against the goal**, light fill + colored number:
    at or above goal = #D3EEDD / #17603B · within 5 points under = #ECEBE7 /
    #4A5160 · more than 5 under = #F6C9C4 / #8E1F17. Count rows stay
    uncolored.
  - **Goals** come from each office's column A on its Focus Report tab (Jenny:
    500 apps, 250 1st booked, 125 showed, 62.5 / 31.25 2nd, 22 offered, 14
    BOB, 14 / 9 new starts; rates 50 / 50 / 50 / 50 / 70 / 65 / 65%).
- Add **Invited to 2nd interviews**: the three "Invite to next –" rows (Booked +
  SMS sent + NA) on the Retention Details report, p=783 (Carlos asked for it).
- Make the "same day as the call list" label match everywhere ("Booked same day
  as the call list").

## 4. Interviewers (new: replaces Camila's ARS tracker)

- Three switchable tables for the week, one row per interviewer:
  **Qualified** (Qualified / Disqualified / Declined / Qualified %),
  **Answered / booked** (Qualified / Answered / Booked to 2nd / %s),
  **2nd round showed** (Booked to 2nd / Showed / retention).
- Source: the ApplicantStream calendar, interviewer = **Done By**. Answered
  comes from Follow Up Status: "Invite to next – Booked" = Answered + Booked,
  "Declined Next Round" = Answered + not booked, "Invite to next – SMS sent" /
  NA = No Answer.
- Show a **"Not marked in AppStream"** row, highlighted, for interviews with no
  Done By, rather than dropping them (52 of 11280's 1st rounds the week ending
  11/21).
- Daily and weekly views. Raf: put the week total next to the interviewer's
  name.

## 5. Bookers (was Recruiters)

- Rename the tab and every label on the card from "recruiters" to **Bookers**,
  the word ApplicantStream uses.

- Keep the table. Add a **Grade** column (A–F, from the weekly grade card), and
  make the name open that recruiter's scorecard (typing, house rules, reply
  speed, week over week).
- Only list recruiters who worked the account that week. Keep their history
  saved so a recruiter who comes back still shows week over week.
- "Raf Hidalgo" and "Rafael Hidalgo" are two rows; merge them.
- Rename "A week" to **Avg. # 1st Rounds Booked / Week**.
- Replace "Interview same or next day" with **% booked same day** (1st round
  held the same day the resume hit the call list). That's the number we
  want high, and "same or next day" hides the gap between them.

## 6. What moves show-ups

- Keep it. Show bars instead of numbers only, and use plain verdicts: "Real
  difference · held in 6 of 6 weeks", "About the same", "Too few to be sure".

## 7. Setup checks (new)

- What ApplicantStream is set to send, checked against the office's own facts:
  address/Zoom/phone in templates, AI replies and buffers (60/60/60), wording
  house rules (never "base pay", never "retail" / "in-store"), saved replies
  with repeat typos, texts that didn't arrive.
- Each check is written in plain words: what's wrong, then "What we compare
  to".
- Each check names the exact messages it found behind a "See which messages"
  toggle (hidden until opened), and labels each one SMS template, email
  template or AI SMS template. It also has a **"Where to change
  it"** dropdown with the ApplicantStream click path (e.g. SMS/Email → SMS
  Templates → pencil → Save → Activate again).
- "Same mistake sent over and over" names the recruiter and shows the text
  that went out, with how many people got it.
- Texts that didn't arrive: point the office to the eStream team
  (support@applicantstream.com), not Aptel, and give them a ready-to-send
  message with their numbers (texts sent, % not delivered, % carrier-blocked)
  and what we think the cause is.
- List the 3 AI timing settings as their own rows, each with its value and
  whether it meets the 60-minute standard: earliest time the AI can offer,
  earliest time an applicant can pick, and the ghosting threshold.
- Needs a Zoom meeting ID field per office to grade against (already on our
  ApplicantStream asks list).

## 8. Ads & job boards

- **Top ads** (This week / This month) is ONE table, one row per ad: Ad,
  1st Rounds Showed, BOB (with %), Avg. Stars. The winner of each column gets
  a green flag on its name ("Most 1st Rounds Showed", "Top BOB", "Top Quality").
  Replaces 3 separate cards that repeated the same ads in different colours.
- **Job boards** moves to the bottom of the tab and starts closed.
- **Ads × Stars** shows only the Highest / Lowest rated cards until opened;
  the filters, full table and by-week view open on click.

- Job board retention (today it's inside "What moves show-ups"), plus Ad Titles
  and Ads × Stars **in Camila's ARS layout (Raf prefers it)**:
  - Ad Titles: Month filter and ad search; "Disqualified – Why" and
    "Declined – Why" boxes; one wide table (Total Interviews, Qualify,
    Disqualified + %, Declined + %, Answer Call, Booked 2nd Rd, Showed 2nd
    Rd, Offered, BOB, then 1–5 Star each with % of Qualified).
  - Ads × Stars: Month filter and minimum-rated control; overall average
    with a star color key; Highest / Lowest rated top-5 cards; a table with
    the average (green above / red below overall), a colored 1–5★
    distribution bar, counts, % 4–5★, % 1–2★, interviews.
  - Source: the ApplicantStream Retention Details report (p=783) →
    "First Interviews Showed Up" list → its Ad and Rating columns, matched
    to the calendar by name and day.
  - The DQ / Declined reasons are not in ApplicantStream. They need a
    reason field (add to the ApplicantStream asks list) or stay typed by
    the interviewers.

## 9. Look

- [Megan to fill in: what you don't love about the look]
