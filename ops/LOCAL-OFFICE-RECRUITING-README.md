# Local Office Recruiting (11580) — How It Works

*Written 12/6/2026 for the "local office recruiting" chat. Entry point for Carlos's own
office: the resume push through the office computer, the recruiting process, the Loom
library, Megan's rulings and audits, and the report automations. This folder mirrors to
a PUBLIC repo branch — no applicant names, no phone numbers, no passwords in here.*

---

## 1. The office at a glance

| | |
|---|---|
| ApplicantStream office | **11580 · Carlos Hidalgo** ("ATT Program") |
| Address, every stage | 1901 N Highway 360, Suite 610, Grand Prairie, TX 75050 (Megan 9/27) |
| Campaigns hired for | NDS (AT&T B2B, Vantura) and Verizon |
| Slack channel | #carlos-hidalgo-office-recruiting-11580 (`C09L1S3MQ1E`) — Slack Connect: Claude can READ it with the Slack tools but cannot post; Lucy 1 posts (`post_note`) |
| RTCL goal | 60% (Dashboard Goals tab). Never 80% — that was an old code comment |
| Indeed accounts | 17, each an Octo Browser profile (tag `carlos`): Peak Sales Strategies, Hawk Specialized Marketing, Titanium TX, Iron Sales Group, Fast Track Strategies, W Edge, Haus Specialized Marketing, Revolt Consulting Marketing, Raw Sales Group Marketing, Magma Inc Marketing, Kinetic Marketing Partners, New Ascendra, Pinnacle Growth Acquisitions, Market Minds, Riot Specialized Marketing, Maverick Strategies, VividReach |

**Weekly goals vs the week of 11/30** — goals from the Recruiting Dashboard **Goals** tab
(`111Bmxx1JvT1UFXaLin7gPH53149WBZhMe0r7CHirHbA`), actuals summed Mon–Sat from its
**Daily Log** tab (AppStream Retention Details, logged by Lucy 2's applicant_tracker; read
12/6 — AppStream's own RTCL number beats this arithmetic):

| Stage | Goal / week | Week of 11/30 |
|---|---|---|
| Applies | 625 | 868 |
| Removed | ≤125 (20%) | 48 (5.5%) |
| Sent to call list | 500 | 642 |
| RTCL (booked ÷ sent) | 60% | ~60% |
| 1st booked / showed | 300 / 150 (50%) | 375 / 198 (53%) |
| **2nd booked** | **75 (50% of 1st shows)** | **60 (30%) — the one stage under goal** |
| 2nd showed | 38 | 37 |
| Job offered / BOB | 28 / 15 | 33 / 24 |
| New starts scheduled / showed | 15 / 8 | 7 / 3 (all on Mon 11/30's orientation) |

**What lands in the channel every day** (seen 12/3–12/6):
- `Lucy Processed Resumes for <day> - N` (N = pushed today, refreshed in place), with the
  **hourly push report** as thread replies: `Carlos 11580 (his computer): N pushed · M left
  @ time · why: …` — red ❌ when 10+ wait. "waiting on Indeed's check" = applicants whose
  read hit Indeed's check on the last run; "Indeed check up" = the machine itself is walled
  (needs the human click); "ran out of time this run" = the 15-minute turn ended.
- Noon + 4pm **recruiting to-do**: who the push found no phone number for, grouped by
  Indeed account, with days waiting (🚨 at 2+ days). 12/6 4pm: 35 across Peak, Hawk,
  W Edge, Revolt, Magma, Market Minds, Raw.
- **1st Round Scorecards** (Lucy) with the day's interview recordings in the thread.
- Team posts: the day's 1st-rounds list, the interviewer's EOD Daily Report, new hires + next week's new starts by campaign.

---

## 2. The relay machine (Carlos's office computer) — the resume push

**What it is.** The Mac at the office. It is enrolled twice — `carlos` and `carlos-b2batt` —
both pointing at 11580 and both **live** since 10/20/2026 (Megan: "just take it live"). It
holds the scoped AppStream login `Lucy Resume Pushing` (`lucyresume`, sees only the push
offices). It has **no Google access, no Slack token, and takes no direct commands.** The
same machine relays the SaraPlus sales alerts (`carlos-b2batt`).

**What it does for 11580.**
1. **Push walk** — 5:30 AM–10 PM every day, 15-minute turns. Opens One App at a Time,
   Indeed applicants only, reads the resume (download first, then the Indeed viewer),
   types the phone in, clicks **Send to AI** → applicant lands on the call list and gets
   the Await text. Checks the Office ID banner before every click.
   - Off Friday 1 PM → **Sunday 3 PM** (fleet reopens Sunday 1 PM; Carlos moved 11580 to
     3 PM on 10/31, `SUNDAY_START_HOUR_BY_OFFICE`).
   - Never removes anyone for "no contact info"; no number = flag and leave. No re-texts
     and no AI-vision read on office machines (image-only resumes stay for a person).
2. **Phone lookups** — 5 AM (and inside the 4 AM / 2:30 PM / 8 PM ad-ledger sweeps since
   12/2): opens each no-number applicant's Indeed account in **Octo Browser**, clicks
   **Call** on the candidate page, saves the number to `output/phone-lookups.csv`; the
   next walk types it in and sends. Non-US (+52) numbers are never typed.
3. **Billing check** — reads every account's All Jobs page for a payment alert; an alert
   = group DM to Carlos + helpers + Megan/Eve; holds feed the live-ads Days Down column.

**How I SEE what it did (it reports, it doesn't answer):**
- Slack: the hourly push report and the noon/4pm to-do in the channel (fastest).
- Lucy 1 queue: `relay_faults carlos [stage] [YYYY-MM-DD]` → full rows land on the
  **'Relay Faults' tab** of AUTOMATION MASTER (`1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw`).
  Stages: `probe-push-health` (every 15 min), `probe-push-stats` (every walk),
  `probe-push-todo` (every live walk), `probe-octo-lookup` (lookup/billing tally).
  It runs on Lucy 1's serial lane — it can sit behind other people's reruns.
- **Direct, no queue (fastest):** this laptop's Sheets token opens the relay workbook
  "Lucy Access App" (`1_5YGHhZ0gCYVZzHl7TPnP-6_75xaI0kcjPinQdVTlKg`) — verified 12/6,
  the 11/16 "can't open it" note is stale. Read the **ICD Faults** tab, office `carlos`,
  today's rows (column constants in `automations/icd_alerts/post.py`: `F_OFFICE`, `F_DAY`,
  `F_STAGE`, `F_DETAIL`…). Same rows `relay_faults` returns. **Never read or print the
  'Relay Keys' tab** (secrets).
- Lucy 2: `rerun nds_oof --share-dump` → which release each office machine has applied
  (the `probe-push-health` row's `release` field says it too).
- 12/6 check, both roads: health ok, live, armed, release 2026.12.06.1, not walled,
  163 sent by 5:16 PM; Lucy 1's `relay_faults carlos` took ~4.5 min (queue), the direct read seconds.

**How I CHANGE what it does (instructions travel with the code):**
- Edit on `main`, then bump the release in **both** places — `automations/icd_alerts/agent_release.txt`
  AND line 3 (`# release: …`) of `agent_files.txt`. Bump only one and every office
  silently installs nothing. Push with `git push origin HEAD:main`; the office pulls on
  its next sweep (never mid-walk).
- Knobs: `PUSH_OFFICES` (live/dry per office key), `SUNDAY_START_HOUR_BY_OFFICE`,
  `RECHECK_BY_OFFICE` (re-read everyone written off as no-number, once — bump the date),
  `oat_processing/octo_kick.json` (run lookups/billing NOW: new `id`, `asked` = now office
  time, ignored after 6 h), `icd_alerts/batch_kick.json` (one-time DRY test run).
- Laptop access checked 12/6: GitHub push over SSH works (dry run), and the laptop's
  Sheets token can queue on Lucy 1's own workbook.

**Things that need a human:**
- Indeed's **"Verify you are human"** box — Lucy never clicks it. Someone clicks it once
  on the office computer's Chrome. Symptom: "waiting on Indeed's check" in the report.
- An Octo profile left open on ANY other computer (e.g. this laptop) blocks that account
  for the office run ("in use on another computer"). Close profiles when done.
- Octo update wall: the job quits/reopens Octo itself (since 11/25); still worth a look if
  every account refuses.

**Read deeper:** `~/alphalete-readmes/RESUME-PUSHING-README.md` (plain language),
`~/recruiting-report/PUSHING-OPERATIONS-README.md` (ledger of what broke and why — its
nightly updater has been failing since at least 12/3: `command not found: claude`),
`~/alphalete-readmes/INDEED-ACCOUNTS-OCTO-SESSION-README.md`.

---

## 3. How our recruiting works (ARS process)

**Pipeline.** Indeed application → One App at a Time (push / Send to AI) → call list
(**Open**) → 1st round (group Zoom) → **Invite to Next** → 2nd round (1:1, in person at
the office) → **BOB** call (offer) → background check → orientation (new start).
Off-ramps: On Hold, Disqualified, Declined (the applicant withdrew), Removed (dupe /
not interested).

**Call-list statuses.** Open → LM1 → LM2 → LM3 (called up to 3 days in a row) ·
No Answer · On Hold (until the day BEFORE the day they can do) · OCOH = oncoming off holds.

**The call loop (CST).** Opens 10:00 → No Answers 11:30 → LM1 1:00 → LM2 2:30 →
LM3+ 3:30. At least an hour between passes on the same list; 40–50 calls an hour;
voicemail only on the first Opens call; book same day when possible; 2+ days out → Hold.

**Confirmations.** 1st round: auto text 60 min before (Message Scheduler), call anyone
unconfirmed ~1 h before; mark Left Message if not confirmed within an hour of booking.
2nd round in person: text 1 h 15 before, call 45 min before; Zoom 2nd: 15 min before.
Call no-shows 10 min after start. Friday 11 AM: orientation confirmation calls.
ITN calls follow each 1st-round slot by ~45 min.

**Audit SLAs (ARS "Auditing Process").** 1st-round confirmations within 1 h (±10 min);
2nd-round within 45 min (±10); ITN within 1 h; every BOB call and job offer marked on
the calendar; text replies timed (applicant text → our reply); templates cross-checked
(address, times, Zoom link, Google listing).

**1st-round script.** Intro → Q&A → company background → pay (weekly $1,000–$1,500 +
bonuses/commission; assistant manager 65–80k salary in 4–6 months; executive manager
$250k+) → schedule (full time, in person, day shifts, 40+ h, some Saturdays) → wrap up
(selected people get a call before 5 PM).

**BOB.** Congratulate, book orientation (Monday), ~2 hours the first day, business
professional, notebook, background check must pass before starting. Then update
AppStream + onboarding checklist, send the recap text, post the Daily Update.

**Recruiter training week.** Mon calls/opens · Tue opens + the loop · Wed confirmations ·
Thu ITN + texting · Fri BOB + retention details. Homework = the Looms below.

---

## 4. The Loom library (42 videos)

All recorded by Aisha Ceron, **Sept 12–20, 2024** — the process still holds, the click
paths may not. 41 are transcribed; "Daily Update & 2nd Round Retention to BOB" is a dead
link (404). Files: `~/recruiting-report/resources/recruiting-context/` (`video-index.md`,
`transcripts/ALL-TRANSCRIPTS.md`).

What they teach: logging in / time zone · call list (resume, ad location, history,
notes, hold, star rating) · **Phone Burner dial session** (30-min live Opens session —
the best single video) · booking, resending, blocked emails, follow-up statuses,
rescheduling 1st/2nd · CLQ (mass-advance a status, only at 500–600 calls/day) ·
SMS/email templates, Message Scheduler, mass SMS, OCOH texts, credits, red triangle ·
BOB, start dates, personal recruits · manual resume push + duplicate removal, Resume
Scooper · reports (Job Ad report, Daily Focus, 2nd-round retention "waves", EOD Slack upload).

Lessons worth keeping: book next day, not days out; hold until the day before; verify
the phone at push time (a bad number breaks the dial session); Indeed's own emails are
blocked, so always get the real email; search by phone to catch duplicates.

---

## 5. Megan's rulings (these beat the ARS doc)

Source: `resources/recruiting-context/megan-overrides.md`, enforced in
`automations/sms_audit/rebuttals.py` (change both together).
1. **Pay** — never say "base". "Weekly pay ranging from $1,000–$1,500 plus bonuses or
   commission" (or the $16–$21/hr paid-training figure).
2. **Location** — name the role they applied to, then the office address.
3. **Group interview** — "Yes, this will be a small group interview." The 1st round is
   always a group; the 2nd round is 1:1.
4. **Never deflect a job question** (pay, D2D, location, hours, role) to the hiring
   manager — answer it. Escalating logistics we can't fill is fine.
5. **No ALL CAPS** company, address or role.
6. **One address per office for every stage** — 11580 = Grand Prairie Suite 610.
7. **Escalation is the handoff** — "Of course — I'll have someone from our team give
   you a call." No time words ("shortly", "today"), never ask them to pick a time.

---

## 6. What the data says (Megan + Claude funnel audit, 10 offices, 4 weeks to 10/24)

- Booked 12,422 → showed 49.7% → advanced 48.1% → showed to 2nd 54.9% → BOB 44.9%.
  **Half of everyone booked never shows** — the biggest loss.
- **Book within 24 hours:** 52.5% show vs 40.2% after. Speed inside the day doesn't
  matter. Coach "clear the list the same day", not a response-time SLA.
- The AI is faster (6.1 h median vs 12.3 h), not better at the same speed.
- Same-day offers don't raise attendance (47.4% vs 47.0%).
- **RTCL** = booked ÷ sent to call list. Read it off Retention Report p=701 (yellow
  "Retention Call List" row) — never derive it. **Mondays always read low** (38–44%) and
  climb to 53–61% by Friday.

---

## 7. Report automations (recruiting)

Catalog read from main on 12/6. OC = the office computer, L1–L4 = Lucy 1–4,
RD = Recruiting Dashboard, VMSB = Vantura Master Sales Board (`1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY`).

**A day for 11580 (CST)**
- 1:10a L2 chain: funnel_board (AppStream p=783 → RD 'Daily Log' → Dashboard/Focus/Manager Matrix) → indeed_source_report (p=702, 11580 full month) → ad_sales_board. 1:00p refresh (indeed → ad sales). 6:15a backstop only if 1:10 failed.
- 4:00a recruiter_stats (L2, RD 'Recruiter Stats'); applicant_tracker morning (L1, org tracker 'Call List'/'2R'); OC ad-ledger sweep + billing.
- 5–7a OC Octo phone lookups. 5:30a–10p OC push every 15 min.
- 6:00a schedule picture (recruiting_day_texts) + 2nd-rounds-by-leader picture (second_round_report, from VMSB 'Daily Update') → 6:30–7:30a Morning Reports PDF to NEW A Players + ATT B2B Leaders.
- 6a–10p hourly push report in the channel; 12p + 4p no-phone to-do.
- 7:05a–9:35p every 30 min: Ad Sales Board fast lane for 11580 + intake watch (Indeed applies vs what reached AppStream; group text to Carlos + Maddie Buck) + since-live.
- Every minute L1 billing-hold watch; every 2 min OC copies VMSB "carlos' live ads" into RD (edit the VMSB copy, never the RD one).
- 2:30p + 8p OC ad-ledger sweeps (VMSB 'Ad Ledger'/'Ad Daily'/'Ad Scorecard').
- ~4p new-start "showed" text to NEW A Players.
- After 5:30p late_join_audit; 6p first_round_scorecards (Fathom → per-interview Google Doc audit + summary thread in the channel, Mon–Fri).
- 8p applicant_tracker evening; 9:30p vantura_contacts_sync.
- Weekly: Sat sms_audit_weekly (ACA workbook); Sun 7p Daily Update status fix; Mon Carlos 1on1s Focus Report + focus-report fixer.

**Hand-run only:** appstream_new_starts, second_rounds_tomorrow, sms_thread_dump, applicant_find_ad, restore_removed. **Retired:** daily_update_fill (Daily Update is typed by hand), captainship_boards, tracker_mirror. Report Library cards on L2 never fire on their own — a timed job needs its own launchd agent.

**Gotchas:** docs/RECRUITING-STACK-README.md and RESUME-PUSHING-README.md still describe 11580 on Lucy 2; moving an office's push = `PUSH_OFFICES` and `ROTATION_BY_MACHINE` in one commit; the RD Daily Log has been wiped twice — never partially rewrite a data tab; errors go to #claudecorrections-and-requests.

---

## 8. Megan's audits

Megan = GitHub `raffi127-ctrl`; Eve (Evelyn Sobrino) = `alphaletereporting-ej`.

| Audit | Runs | What it checks | 11580 |
|---|---|---|---|
| **Applicant SMS audit (ACA)** — `sms_audit/` | Live, Sat on L2 → ACA sheet `1-yZp0cPcmt7KPsMV6ZZWm88igN3ejRl45QV_V1v4Mhg`, tab "11580 Carlos Hidalgo" | funnel texted→booked→showed, AI vs person, reply speed, every answer vs the approved rebuttal, house rules, texts after STOP | yes, weekly through WE 12/4 |
| **ICD Recruiting Audit** — `sms_audit/icd_audit.py` | on demand (`/recruiting-audit` to the Jiraiya bot) | grade card vs targets (its RTCL target is 80% — the Goals tab's 60% is the one Carlos uses) | on request |
| **AI Settings / escalations** — `pull_ai_settings.py` | hand-run on L2 (`sms_ai_settings --office 11580`) | AppStream AI tab: name, address suite, timing buffers (60/60 standard), escalation rows, deflection, caps | last pull 11/19 |
| **Applicant Stream Grade Card** — `applicant_stream_card/` | Sun on L2, **11280 only** | top 3 fixes, a card per recruiter, weekly stats, setup vs standard | one hand-made card 11/16 |
| **Booking-call audit (Ringover)** | hand-run, never went live | 16-item call rubric (DRAFT) | — |
| **1st Round Scorecards** (Eve) — `first_round_scorecards/` | Live, Mon–Fri after 6 PM | each Fathom recording vs the office's own script, 11 items, red flags (retail, base, 9–5, off-script pay) | daily thread in the channel |
| **Late Join Audit** (Eve) | Live, Mon–Sat after 5:30 PM | "Late Join" marks only fair 5+ min after the slot | yes |

**What the audits say about 11580 (Nov–Dec):**
- AI Settings faults: AI named "Valery" = same as the escalation contact; earliest offer 15 min (standard 60); interview length 15 vs Await text's 20; address has no suite; **all 50 escalation rows Silent with no message** — the approved reply set was never applied here (only 11280 + 24065 were rebuilt).
- ACA weeks 11/6–12/4: 54–67% of bookings by the AI; AI books show 46–60% vs people 41–55%; recruiters reply in 14–19 min median, the AI in 1; 45–71 applicants a week wait 2+ hours; **2–5 a week texted after saying STOP**; a saved pay reply says "base salary… $800–$1,200 weekly" (flagged every week); "retail" used twice.
- 1st-round scorecards, last two weeks: 32 of 34 interviews quoted pay off the script, all 34 missed the wrap-up, scores 51–72. The 12/4 card: Miroslava, 6 interviews, all 6 off-script pay + missed check-ins + missed wrap-up.

**Rulings Megan added beyond §5:** never "retail" / "in-store" on B2B campaigns (11/17); AI replies ≤250 characters, ≤2 segments, "Reply STOP to opt out" on every active template; the AI's name is never a real teammate's and differs from the escalation contact.

**Open for Carlos:** which pay line 11580 uses (texts $800–1,200, script $1,200–2,000, Raf's $1,000–1,500); apply the approved escalation replies + weekly grade card to 11580?; earliest-offer buffer (15 vs 60 min); current Zoom room; company name on texts (Vantura vs Alphalete).

---

## 9. Open items

- **16 of 17 Indeed accounts signed out in Octo on the office computer** (all but Magma),
  seen 12/5 8 PM, 12/6 4 AM and still at 12/6 2:45 PM. Until a person signs them back in,
  the phone lookups and the billing check are blind for those accounts (the 12/6 4 PM
  to-do had 35 waiting on a number). Before 12/6 the billing check misread the sign-in
  page as "ok" — fixed 12/6 (commit 4030fc8f1), so "17 ok" on earlier days is not proof.
- PUSHING-OPERATIONS-README's nightly updater (`com.alphalete.pushing-readme` on this
  laptop) fails every night: `command not found: claude`.
