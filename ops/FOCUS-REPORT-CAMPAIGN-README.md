# Focus Report Campaign Metrics — System README

_Last updated: 2026-11-29 by Claude (catch-up covering 10/02–11/28 — the
daily updater had not updated this file since 9/30). This file is the source of truth
for the per-campaign sales-metrics block on the org Focus Report — and, since
10/02, on the SCI Recruiting Dashboard's Focus Report too. Read it fully
before changing ANYTHING in this system — the second half is a playbook of what
typically breaks when you make a change, learned the hard way on 8/23.
Auto-updated daily at 7 PM CT by the scheduled task
`focus-report-readme-daily-update` (see §8 — it was stuck 9/30→11/29). Companion docs:
RECRUITING-DASHBOARD-README.md (the whole workbook), CAPTAINSHIP-MASTER-README.md
(the captainship fleet this mirrors), LUCY2-OPERATIONS-README.md (deploys/queue),
repo `docs/RECRUITING-STACK-README.md` (the SCI book split, section from ~line 290)._

---

## 1. What this is

The **Focus Report** tab of the **Alphalete Recruiting Dashboard**
(`111Bmxx1JvT1UFXaLin7gPH53149WBZhMe0r7CHirHbA`) shows, below the recruiting
funnel (rows 4–27), a **campaign zone** in rows **30–73**: per-campaign sales
metrics for the people in Carlos's Tuesday "Carlos/Raf's One on Ones". Pick a
manager in A1 and the block redraws for THEIR campaign — different rows,
labels, and bands per campaign. Color key sits below at row 76. Since 10/02
the same zone also renders on the SCI Recruiting Dashboard's Focus Report
(see the two-workbook table below).

Built 8/23 (proposal artifact:
https://claude.ai/code/artifact/d8c7024e-40b9-4ff5-8df3-154869d34500).

**Two workbooks since 10/02** (`1a51e1bc0`, the captainship split). The same
zone, same geometry (A30 start, color key A76), same layout rows, lives in:

| Book | Id | Roster source | Focus Report picker (`build.py:1448`, `ORG_NAMES + CAMPAIGN_ONLY`) |
|---|---|---|---|
| **Alphalete Recruiting Dashboard** | `111Bmxx1JvT1UFXaLin7gPH53149WBZhMe0r7CHirHbA` | `automations/funnel_board/roster.py` (default) | the 29 org people (incl. South Shore) + MJ + Akib. Group picker label "Org". |
| **SCI Recruiting Dashboard** | `1aWWdtMtv1ivZa8fv10cbEzJJUNrO7h9YA8fVvfiRqlg` | `deploy/sci-roster.json`, loaded via `RECRUITING_ROSTER_JSON` | the 18 sci-roster owners only. Group picker label "Owners". |

The 15 captainship-only owners (Jamis, Jackie, Noah, Jeff Starr, Kinsey,
Vincent, George, Justin, Joshua Murphy, Joey, Dhyey, Sabrina, Alexander
Badawi, Nicolas Lujan, Stefan Cameron) moved to SCI; Luke Baldwin, Adrian
Sarabia and David Pisikian were added there 10/03. Carlos and Atef were on
both rosters and stay Alphalete-only ("in both → org wins"). Production
`roster.py` `CAPTAINSHIP = []` on purpose. The SCI book is a Drive copy of
the Alphalete book, so it has its own hidden `Campaign Log` and Info Box
(and a copy of the bound Goal Sync script — see §5 Apps Script entry).

**Who gets what** (map lives in `automations/org_campaign_metrics/layout.py`
`MANAGER_CAMPAIGN`, lines 41–69; the ONE map is written to both books):

| Manager | Campaign | Shows on | Block source |
|---|---|---|---|
| Carlos Hidalgo, Atef Choudhury | `b2b_att` | Alphalete | COMPUTED from ATTTRACKER-B2B ORDERLOG (one export, all owners tallied at once) + ACTIVATIONRATES/CHURNRATES crosstabs. Until 9/7 the owners were MT-tab copies off the Captainship Dashboard — that workbook is IN THE DRIVE TRASH and retired as a source. |
| The other captainship owners with a sales board (Jamis, Jackie, Justin, Joshua, Dhyey, Jeff, Kinsey, George, Joey, Vincent, Sabrina) + Nicolas Lujan (via `pull_b2b.EXTRA_MANAGERS`) | `b2b_att` | SCI | same computed source — **14 b2b managers in all** (Carlos + 12 `captainship_boards.config.OWNERS` + Nicolas) |
| Ryan McSpadden, Roshan Amin | `box` | Alphalete | B2BBOXEnergyTracker views + the BOX order log |
| Khalil Mansour, Maxamad-Amin Aden | `nds` | Alphalete | NDS-SN (RES-ATT-OOF) workbook views |
| MJ Malhas, Akib Chowdhury | `limbo` | Alphalete | manual TEAM rows only (Head Count / Leaders / People in Training) |

Both books get rows for every manager; rows for someone not on a book's
picker are inert (by design, `deploy/org_campaign_metrics.sh` comment).

**Unmapped on SCI → empty zone**: Noah Dubale (no sales board, by design),
Alexander Badawi, Stefan Cameron, Luke Baldwin, Adrian Sarabia, David
Pisikian have no `MANAGER_CAMPAIGN` entry. Whether that is intended for all
of them is open (§8).

**Carlos is mapped `b2b_att` but sells NDS now** (`739c43301` 11/22 "carlos
is nds now", `f342c5912` 11/27, `1fa44345d`). Live read 11/29: in the
Alphalete Campaign Log, WE 10/18 and every week from WE 11/08 on carry only
Activation (slot 24) and Churn (slot 25); WE 10/25 and 11/01 still had small
b2b counts (Total Apps 1). No commit has remapped him. Open (§8).

MJ + Akib are **CAMPAIGN_ONLY** picker entries (`funnel_board/roster.py`) —
on the Alphalete Focus Report picker but NOT in the org: their funnel rows read zero
**by design**, they have no AppStream office being pulled and no Goals row.
SCI's `campaign_only` is `[]`.

## 2. Architecture (why it survives the hourly wipe)

The core constraint: **`funnel_board/build.py` wipes and redraws the ENTIRE
Focus Report tab every hour** (4am + :05 past every hour, on Lucy 2). Nothing
hand-placed on the tab survives 60 minutes. So the zone is split into two
layers:

1. **Rendering (code, redrawn hourly)** — build.py draws a *generic* 44-row
   zone: every cell is an INDEX/MATCH formula keyed on the A1 picker. Labels,
   band headers, values, goals — ALL lookups. Band colors paint via
   conditional-format rules keyed on a hidden helper column (one col past the
   last week block) that resolves each row's "kind". Styling: everything
   centered, data bold, hard row rules, thick black week separators —
   deliberately matched to the captainship block (Carlos, 8/23).
2. **Data (the hidden `Campaign Log` tab, NEVER wiped)** — build.py only
   *ensures it exists*; it is not one of the five owned tabs. Columns:
   - `A:B` manager → campaign map
   - `D:H` layout: key `campaign|slot`, kind, label (what each row SAYS)
   - `J:N` values: key `manager|weekISO|slot`, value as **display TEXT**
   - `P:R` goals: key `manager|slot`, value as text

   **One Campaign Log per book.** build.py (lines 455–460) ensures a hidden
   `Campaign Log` in whichever book `FUNNEL_SSID` points at. A:B and D:H are
   identical in both (stamper rewrites them from `layout.py` each run). J:N
   and P:R are NOT:
   - History is split by picker (live read 11/29): Alphalete holds WE 1/04→
     for Carlos/Atef/BOX/NDS (Max from 3/08) but only WE 10/04→ for the 12
     owners; SCI holds WE 1/04→ for the owners (Joey, Vincent from 1/18;
     Nicolas from 8/30) but only ~9 weeks for Carlos/Atef. The owners'
     pre-10/04 rows exist only in SCI — no commit records why (§8).
   - Goals are seed-only **per book**, so they diverged: e.g. BOX SPR 5.8
     (Alphalete) vs 4.4 (SCI), NDS 7.5 vs 8.0.
   - No header row in J:N in either book (row 1 is blank in Alphalete, a
     data row in SCI).

**Values are TEXT on purpose** ("288", "6.4", "79%"): one slot is a count for
BOX and a rate for NDS, and a Sheets cell holds only ONE number format. The
grading CF compares `VALUE()` of the text against the goal. Weeks are Mon–Sun
keyed by the **Sunday ISO date** (matches the funnel's WK columns; row 2 holds
the date serials the formulas `TEXT(...,"yyyy-mm-dd")` against).

**Slot kinds**: `hdr` (ink super-band) · `band0-4` (TEAM/PRODUCTION/PRODUCT
MIX/QUALITY/NATIONAL, funnel stage palette) · `m` (automated) · `mm` (manual)
· `mg` (manual + goal + graded — Head Count) · `g` (auto + goal + graded —
weekly units, Sales per Rep). Goals live in violet cells; grading = green
≥95% of goal / yellow 90–95% / red <90%, colored-number style.

**Adding/changing a campaign's rows is a DATA change, not a build.py change**:
edit `layout.py`, run the stamper once (it rewrites the layout section), done.
build.py never needs to know. Zone capacity is `N_SLOTS = 44` rows.

## 3. The moving parts

| Piece | Where | Runs |
|---|---|---|
| Zone renderer | `automations/funnel_board/build.py` (`campaign_zone()`, `CAMP_Z0`) | inside every funnel_board rebuild (hourly, Lucy 2) — `deploy/funnel_board_hourly.sh` runs it TWICE: Alphalete pass, then SCI pass (`FUNNEL_SSID=1aWW…` + `RECRUITING_ROSTER_JSON=deploy/sci-roster.json`); a failed SCI pass fails the run |
| Rosters | `automations/funnel_board/roster.py` (Alphalete: `ORG`, `CAMPAIGN_ONLY`, `SOUTH_SHORE_NAMES`, `ORG_LABEL`, `BOARD_GROUPS`; `CAPTAINSHIP = []`) and `deploy/sci-roster.json` (SCI: `org`, `org_label: "Owners"`, `board_groups`) | read by build.py; the JSON replaces every roster list when `RECRUITING_ROSTER_JSON` is set |
| Layout + campaign map | `automations/org_campaign_metrics/layout.py` | imported by build.py AND the stamper |
| Store writer | `automations/org_campaign_metrics/sheet.py` (RAW upserts, merge-by-key, never deletes). Target book: `ORG_CAMPAIGN_SSID` → `FUNNEL_SSID` → Alphalete (line 30). Reads go through `_get` (line 50: 60s timeout, 5 tries, retries 429/5xx, drops pooled connections on timeout) and `_get_json` (line 87: **raises on any non-200** — never treats a failed read as empty) | called by stamper/backfills |
| Daily stamper | `automations/org_campaign_metrics/run.py` (`--write`; dry by default; `--only`, `--skip-tableau`, `--ssid <book>` line 113; writes a run manifest via `_file_manifest` so a clean run closes its incident) | standalone LaunchAgent `com.alphalete.org-campaign-metrics` on Lucy 2, **daily 8:30 AM CT** → `deploy/org_campaign_metrics.sh` (see below). The Report-Library card `org_campaign_metrics` is a manual button only (`on_scheduler:false`, `base_args []` = dry run) |
| Agent installer | registry id `install_org_campaign_metrics_agent` (`on_scheduler:false`, `base_args ["org-campaign-metrics"]`) | manual `lucy rerun`, only when the plist changes |
| Pullers | `pull_b2b.py` (computed for all **14** b2b managers: Carlos + 12 `CB.OWNERS` + `EXTRA_MANAGERS` Nicolas), `pull_box.py`, `pull_nds.py` | inside the stamper |
| History backfills (one-shot) | `backfill_carlos_b2b.py`, `backfill_box.py`, `backfill_nds.py` | manual, done 8/23 |
| Two-way edit sync | Apps Script "Goal Sync" bound to the workbook (source mirror: `automations/funnel_board/appsscript/goal_sync.gs`, `CAMP_Z0 = 30`, `CAMP_SLOTS = 44`; same project also holds `ad_plan_mirror.gs` since 10/05). The SCI book has its own copied project — whether it was ever updated after the copy is unverified | onEdit, human edits only |
| Manual SCI funnel handle | `automations/sci_dashboard/run.py`, registry `sci_recruiting` (`--steps funnel` / `indeed` / `adsales`) | manual only; covers funnel/indeed/ad sales, **NOT the stamper** (use `--ssid` for that) |

**The stamper wrapper, top to bottom** (`deploy/org_campaign_metrics.sh`):
1. `pgrep` guard — skip if a run is already going.
2. Main pass `run.py --write` → Alphalete book.
3. Record `PASS1_LINES` (log line count after pass 1).
4. SCI pass `ORG_CAMPAIGN_SSID=1aWWdtMtv1ivZa8fv10cbEzJJUNrO7h9YA8fVvfiRqlg run.py --write`
   — re-pulls Tableau and writes the same tuples (same-day b2b ORDERLOG CSVs
   are reused from disk: cache is keyed by window).
5. If either pass failed: sleep `ORG_CAMPAIGN_RETRY_WAIT_S` (1200s), re-run
   ONLY the failed pass(es) once.
6. For each still-failed pass, build a RERUN line (SCI names `--ssid 1aWW…`).
7. `FAILED_END` picks the log slice the alert shows (the failed pass's tail).
8. `notify.post_alert` with incident key `standalone-org_campaign_metrics`.
9. Exit non-zero if either pass still failed.

The plist is unchanged since `d3ac3f772`; the shell script is read fresh on
every run, so wrapper changes need only a deploy, not a reinstall.

**Why 8:30 AM**: after the Box Tableau extract lands (~7–8am). (The old
second reason — waiting for `captainship_boards` to fill `MT · Atef` at
6:30 — died with the MT copy on 9/7.) Known cost: after the ~20 min of
Tableau pulls the Campaign Log read lands around 08:54–09:02, right when the
:05 hourly rebuild writes the same workbook — the cause of most morning
failures 11/03–11/24. The time was kept; it is mitigated by the read retries
and the 20-minute late retry (§5).

**Typing on the sheet**: manual ✎ TEAM numbers go in the **WK column**; violet
goal cells in column B. The Goal Sync script catches the edit, writes it into
Campaign Log, and restores the formula — so typed numbers survive the hourly
wipe. Day cells are NOT tracked (v1 is weekly); typing there gets reverted
with a toast. Automated rows revert with a "this row is automated" toast.

**Goal semantics** (since 9/7, every campaign the same): goals are
**seed-only** — SPR goal seeds from the campaign's national average (newest
week), weekly-units goal seeds from HeadCount-goal × national SPR, and after
that the stamper never overwrites — typed goals live forever. (b2b goals
used to be stamped from the MT tabs; those copies are retired.)

**History**: production metrics are backfilled to WE 1/04 (Max Aden from WE
3/08 — his true first week on the NDS tracker, verified absent before that).
Ranks, acceptance/churn/drop rates CANNOT be backfilled anywhere — the
trackers compute them live and keep no archive. They accrue weekly from 8/23
forward via the stamper.

## 4. Deploy + test workflow

- Deploy: commit on the laptop → `git push origin HEAD:main` (Lucy 2 tracks
  `main`; the old "also push `HEAD:resume-pushing-v2`" rule is obsolete —
  superseded, per LUCY2-OPERATIONS-README / "Lucy 2 tracks main") → queue `update` on Lucy 2 ("Mini Control -
  Lucy 2" tab of `1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw`) → the next
  hourly rebuild picks it up, or run build yourself (below).
- **Test on a copy first, always**: Drive-copy the workbook, then run
  build.py against it — `FUNNEL_SSID=<copy-id>` env plus a FUNNEL_DATA
  payload reconstructed from the copy's own Daily Log (harness pattern:
  scratchpad `rebuild_test.py` from 8/23; run.py's history loader is the
  recipe). The stamper takes `ORG_CAMPAIGN_SSID=<copy-id>` or `--ssid <copy-id>`
  (sheet.py also falls back to `FUNNEL_SSID`). To test SCI-roster rendering,
  also set `RECRUITING_ROSTER_JSON=deploy/sci-roster.json`.
- Forcing a live redraw without waiting for the hour: same harness pointed at
  the live id — it re-renders from the existing Daily Log in ~2 min, no
  AppStream scrape. Safe because the loader reads the FULL log first (see
  §6, the 8/20 lesson).
- Manual stamper run: `python -m automations.org_campaign_metrics.run --write`
  (add `--only b2b|box|nds`, `--skip-tableau`, `--ssid <book-id>`). Dry run
  prints every tuple.
- Re-running on Lucy 2 after a failure — **one book per run**:
  - Alphalete: `lucy rerun org_campaign_metrics --write`
  - SCI: `lucy rerun org_campaign_metrics --write --ssid 1aWWdtMtv1ivZa8fv10cbEzJJUNrO7h9YA8fVvfiRqlg`
  - A bare rerun (no `--ssid`) only writes Alphalete; without `--write` it is
    a dry run (`base_args []`). The Slack alert's RERUN line names the right
    command for whichever pass failed — use it.

## 5. ⚠️ CHANGE PLAYBOOK — what typically breaks, and what to check

This is the section to re-read before ANY change. Each entry: the change →
what breaks → what we did / what to look for.

**Changing the recruiting funnel's length (adding/removing METRICS rows in
build.py)** → moves the zone off row 30, but the installed Goal Sync script
HARDCODES `CAMP_Z0 = 30` — typed goals would silently land on the WRONG
Campaign Log slots. build.py prints a loud `!! CAMPAIGN ZONE MOVED` warning
(it deliberately does NOT die — see next entry). Fix layout.py `ZONE_START`
AND re-install the updated goal_sync.gs together. **Since 10/02 that means
TWO installs** — the Alphalete and the SCI book each have their own bound
Goal Sync project, and both books run the same build.py/METRICS, so the zone
moves in both. (Checked 11/29: METRICS = 24 rows → `CAMP_Z0 = 4+24+2 = 30`
= `ZONE_START`; no drift in either book.)

**Making build.py fail after the wipe** → the wipe (`updateCells fields:*` on
all five tabs) runs EARLY; any exception after it leaves the whole dashboard
BLANK until the next successful run. That's why the zone-moved check is a
warning, not a SystemExit. Never add a hard failure between the wipe and the
value flush. Related, the 8/20 pre-history lesson: a run that can't READ the
existing Daily Log must refuse to run, or it replaces months of history with
one day (run.py already guards this — don't weaken it).

**Running build.py on a single-roster book (no captainship people)** → 10/02,
first SCI build: 400 at `requests[345]` — with 0 captainship the Goals tab's
captainship box border range came out inverted and the whole format batch
failed (`957746383`). Fix: the captainship box title/header/border only draw
`if _CAP_PART:`; scrub/legend anchors use `max(...)`. Check this path for any
single-roster book or an org list long enough to push the org box to row
30+. (Goals tab, not the zone — but a failed format batch breaks the build.)
Also expected once per new copied book: the copied Daily Log guard stamp
fires one false "drift" notice to #claudecorrections on its first run.

**Treating a failed Sheets read as "empty" in the stamper** → would WIPE the
Campaign Log. Upserts are read-merge-rewrite from row 2: if the read of J:N
comes back empty, `upsert_values` rewrites `'Campaign Log'!J2` with only
today's tuples + 50 blank rows (every stored week, TEXT history and Goal
Sync edits gone); `upsert_goals` re-seeds over typed goals at `P2` because
`seed_only` can't protect a goal it was told isn't there. Found 11/20: a
429 error body was indexed as data (`KeyError 'sheets'` in `ensure_tab`) —
it crashed before any write that time, but the same 429 one read later
(`_read_block` did `.json().get("values", [])`) would have wiped it. Fix
`2ded0f7f2`: every read goes through `sheet._get_json`, which raises on any
non-200; a 200 with no `values` key is still a genuine empty block.
`test_failed_read.py` pins this (zero POSTs after a failed read). If the
stamper dies with `RuntimeError GET … -> 429/403/5xx`, that is the guard
working — re-run, never hand-edit the log, never weaken the guard.

**Morning Sheets ReadTimeouts on the Campaign Log read** → the scheduled
stamper died on the ~9:00 Campaign Log read on 11/03 (log: `read timeout=120`),
11/04, 11/14, 15, 17, 20, 21, 24 ("6 of 10 mornings", `646d227d6`; 11/20 is
listed as a timeout in the `sheet._get` docstring but `2ded0f7f2` records it as
the 429 → `KeyError 'sheets'` above). A 10/31 hand re-run (~13:51) also hit a
ReadTimeout. Hand re-runs later in the morning passed. Causes (code
comments): the Sheets session sat idle 20+ min during the Tableau pulls so
its pooled connection went dead, and funnel_board's :05 rebuild writes the
same workbook. What we did, in layers: `44d82f247` (10/05) 3 retries with
backoff → `82e865a55` (11/21) 60s read timeout, 5 tries, `S.close()` to drop
pooled connections then 15/30/60/90s backoff, fresh `sheets_session` after
the Tableau pulls (`run.py:164-168`) → `646d227d6` (11/24) the wrapper waits
1200s and re-runs only the failed pass. A failing day now finishes ~20+ min
later and the alert comes after the retry. If it still fails after the
retry, use the alert's RERUN line.

**Alert shows the wrong pass's log tail** → 11/04: pass 1 died on a read
timeout, but the alert printed the tail of the clean SCI pass, hiding the
error. Fix `9fe147b36`: `PASS1_LINES` records where pass 1 ended; when SCI
is clean the alert shows pass 1's last 15 lines (`FAILED_END`). After a
failed main retry, `PASS1_LINES` is reset so the alert shows the retry's
own error. Any new pass added to the wrapper needs its own slice marker.

**Re-run hint that can only repair one book** → before 10/12 the alert always
said `lucy rerun org_campaign_metrics --write`, which only writes Alphalete;
`lucy rerun` can't set env vars, so an SCI failure couldn't be repaired from
the queue. Fix `7301d9e15`: `run.py --ssid`, and the alert names a re-run per
failed pass. Check which pass failed before re-running (§4).

**Incident key not `standalone-<report id>`** → a clean re-run never closed
the ticket: `resolve_report` / `keys_for_clean_run` only look up
`standalone-<id>`, and the wrapper used free text `org-campaign-metrics-failed`
(10/12). Fix `a7a8e5008`: key `standalone-org_campaign_metrics`. Also needed:
the run manifest (`b9009f1ea`, 10/05) — without it a clean run still read
"nothing can confirm it delivered". Uncertain: whether the SCI pass's
manifest replaces the Alphalete pass's (same report id).

**Renaming labels — anywhere** → almost everything in this system matches by
LABEL, not position:
- MT · Atef col-A labels → `pull_b2b._MT_TO_OURS`. Incident 8/23: the MT tab
  says "New Internet **Sales**" while the map had "New Internet" — six
  product-mix rows silently skipped (the puller logs
  `labels not found on MT tab (layout drift?)` — WATCH for that line).
- layout.py labels → pullers key on `slots_by_label()`; rename a label in
  layout.py and every puller that references the old string silently stops
  stamping that row. Grep the module for the old label before renaming.
- Focus-row labels on the Carlos 1on1s / captainship sheets are matched by
  label too (house-wide convention). Renames are how reports die quietly.

**Editing Campaign Log by hand / with USER_ENTERED** → values MUST stay text.
`valueInputOption=USER_ENTERED` coerces "79%" → 0.79 and "8.23"-style strings
→ dates, and then every zone lookup returns numbers the TEXT-formatted cells
render wrong and `VALUE()` grading half-works. All code writes RAW. If you
must hand-fix a value, prefix nothing, just make sure the cell format on
Campaign Log stays `@`/text (the Apps Script sets `setNumberFormat('@')`
before writing for exactly this reason).

**Two writers on Campaign Log at once** → upserts are read-merge-rewrite of
the whole J:N block; concurrent writers lose rows. The stamper (8:30am),
backfills, and the Apps Script all write it. Run backfills OUTSIDE the 8:30am
window; a lost typed-goal is recoverable by retyping, a lost backfill week by
re-running the backfill (they're idempotent). This is per book: the wrapper
writes Alphalete then SCI one after the other by design, never in parallel —
and the `pgrep` guard skips a run if the previous one is still going.

**Tableau view changes (SmartCircle republishes constantly)**:
- **CHURNRATES (B2B)**: the BASE view auto-restores a broken team-filtered
  custom view that excludes most owners — always pull the **ALLTEAMCHURN**
  custom view URL (in pull_b2b). Same class of bug killed opt_phase_carlos
  on 6/01.
- **Multi-row crosstabs**: ACTIVATIONRATES/"Activation Office" and
  CHURNRATES/"ICD Churn" carry 3 rows per ICD with an UNNAMED subrow column.
  Incident 8/23: naive first-row matching grabbed 'Activated SPE/SP' (a
  count) as Carlos's churn → **375.0%** on the dashboard. Match the subrow
  ('Activation %' / 'Churn Rate'), never the first owner row.
- **BoxSalesMetrics**: its saved week filter LAGS (found pinned 8 weeks stale)
  — every pull must pin `?Sale Date Weekending=<ISO>` in the URL.
- **Box ORDERLOG**: the saved Contract ID quick filter re-pins itself to a
  stale snapshot; box_order_log's window hook force-releases it and forces a
  70-day date window at pull time. Screenshots/other consumers that skip the
  hook show truncated data.
- **NDS ORDERLOG**: saved Start/End dates drift (found pinned 5 weeks back) —
  always pass `?Start Date=&End Date=&Search Date Range=Order Date`.
- **NDS "Sales Week" filter is NOT URL-pinnable** (field name ≠ caption; ISO,
  M/D/YY and the fiber-style caption are all silently ignored). backfill_nds
  drives the filter in the UI and verifies every export against the
  crosstab's own week-ending banner — several stale mid-flight exports were
  caught only by that check. Copy that pattern for any week-driven NDS pull.
- **Worksheet renames**: crosstab pulls name the worksheet ("Sales Metrics",
  "ICD Churn", "Metrics Call Last week data (Internet)"…). A Tableau rename
  takes the report down for a day — the pullers log which sheet they asked
  for; check that first when a pull dies. Case 10/31: the Tableau view split NDS
  "Low Metrics Owner" into "- All Time" and "- Last Week"; the NDS low-metrics
  rows went missing, and the 120-char log cut hid the new names. Fix
  (`f4b32d2a3`, `bd6e237d5`): full failure line now printed
  (`[nds] pull failed '<sheet>' … saw N thumb(s): [...]`), `LOWMETRICS_SHEET =
  "Low Metrics Owner - Last Week"` (`pull_nds.py:74`), and `renamed_sheet()`
  (`pull_nds.py:134`) falls back to the single "Low Metrics" sibling that says
  "owner", else the only other "Low Metrics" sheet — never "Low Metrics Flags",
  and two candidates is a guess, so still a miss. On a rename: read that line, update the constant.
- **Crosstab grows a grouping/header row** → 10/05: the BOX Daily Tracker
  Metrics crosstab gained a row (`['', '', 'ELE', 'ELE', 'Gas', …]`) above the
  real header and BOX "Rank on the Tracker" disappeared. Fix `6f297c430`:
  `pull_box._tracker_rank` finds the header row (has both `Rank` and `Owner
  Name`) in the first 5 rows. Find headers by column names, never assume row 0.
- **BOX order log "Owner & Office" dropdown** → 11/24: the view gained a new
  "Owner & Office" dropdown; for
  Raf's login it opened on ROSHAN AHMAD, so all-owners pulls returned
  Roshan's rows only (and Escape cancelled the (All) tick while the code
  still reported it released). Fix `646d227d6`: `date_window_hook(...,
  all_owners=True)` sets it to (All) and presses Apply; if the release can't
  be confirmed the BOX pull aborts ("BOX pull aborted: could not confirm the
  view's filters…" → `!! box pull failed`). BOX numbers suddenly one owner
  only → check the Owner & Office verdict in the log.
- **b2b ORDERLOG.csv direct URL** → 11/25 it started returning another
  worksheet; `_fetch_csv` now goes through the crosstab download (`1fa44345d`).
- **Empty Monday ORDERLOG** → on Mondays the b2b window is today only and
  Tableau answers 200 with a 1-byte body. Until 10/05 that raised and b2b
  "failed" every Monday. Fix `2f22c79b9`: `pull_b2b` treats it as "order log
  has no rows for the new week yet" ONLY when `upto == monday` and the error
  says `status=200` (`pull_b2b.py:319`); any other day an empty export still
  fails loudly. 10/12: answers 200/1B, 200/1B, then a one-off 500 — the 500
  was raised, the guard missed, and the SCI pass dropped (= did not stamp)
  every b2b value, closed week included. Fix `7301d9e15`: `_fetch_csv`
  raises the remembered 200-tiny answer over a later error. Monday b2b
  failure → check the `[csv] attempt` lines for any status=200 tiny body.
- **Monday re-count of the closed week** → b2b used to stamp only the current
  week, so Sunday's sales never landed. Since `14b547742` (10/05) Mondays also
  pull the previous Mon–Sun ORDERLOG and stamp it under that Sunday (log tag
  `closed wk`). Count slots only — quality slots (activation/churn/rank) come
  from live crosstabs and are current-week only. Export cache is keyed by
  window (`b2b_orderlog_<mon>_<upto>.csv`), so the two pulls never share a
  file.
- **`COUNTED_PRODUCTS` renames** → Tableau renamed AIR/AWB to "AIR" on 9/23;
  `captainship_boards/config.py:40` now carries `"AIR"` too.
- **Date rows read FORMATTED can lose the year** ("8/23") — MT week headers
  are read as serials (UNFORMATTED) for exactly this reason.
- **Extract timing**: the Box extract lands ~7–8am CT; numbers pulled before
  that are yesterday's. NDS/D2D1 tracker lags ~a day on "today".

**Changing rosters** → _(updated 11/29: since 10/02 there are two roster
files.)_ **First decide which book.** SCI owners go in
`deploy/sci-roster.json` (`org`, plus `board_groups` for per-captain board
groups); Alphalete people go in `funnel_board/roster.py`. Never put anyone
back into roster.py's `CAPTAINSHIP` (production is `[]` on purpose). A
Focus Report campaign block still needs a `layout.MANAGER_CAMPAIGN` entry —
that one map is written to both books; without it the person gets an empty
zone (today: Badawi, Cameron, Baldwin, Sarabia, Pisikian, Noah). A blank
office id in sci-roster.json makes every SCI funnel pass try discovery
(Cruz Venegas: blanked 10/03 `95e1fd406` after office-switch failures,
then removed 10/19 `1bf265a85` because discovery kept failing). Original
rule, still true within roster.py: org vs captainship vs CAMPAIGN_ONLY all
live in `funnel_board/roster.py` and are load-bearing in different views
(captainship is now `[]`). Adding
someone to ORG puts them on EVERY org view (board, matrix, goals). Adding to
CAMPAIGN_ONLY puts them ONLY on the Focus Report picker (funnel rows read
zero — expected). Spelling must match the picker/Daily Log exactly — see the
name-variant table in each puller (e.g. Tableau says "ROSHAN AHMAD
[Sapphire Marketing]" / "MAXAMAD ADEN…"; picker says "Roshan Amin" /
"Maxamad-Amin Aden").

**Apps Script edits** → the installed copy in the workbook's bound "Goal
Sync" project is what runs, NOT the repo mirror — change both or they drift.
Install via Extensions → Apps Script, paste over Code.gs (clipboard trap:
use `LANG=en_US.UTF-8 pbcopy` or non-ASCII glyphs mangle — the '·' bug from
the captainship install). The onEdit is a SIMPLE trigger: fires for human/UI
edits only, never for API writes (that's why the stamper's writes don't loop).
Since 10/05 the Alphalete project also holds `ad_plan_mirror.gs` (one extra
UrlFetch scope) — re-pasting means keeping both files. Since 10/02 the SCI
book has its own copy of the project (came with the Drive copy); whether it
has received any update since the copy is UNVERIFIED — if it isn't
installed/working there, typed manual + goal edits on the SCI Focus Report
would revert at the hourly wipe.

**"Manual rows are blank" reports** → check whether they were ever typed
before debugging. Atef's Head Count/Leaders/People-in-Training render blank
because they're blank on MT · Atef too — nobody has typed them anywhere.
Blank-manual ≠ broken sync.

**Lucy 2 queue behavior** → single-threaded: a long queued job (e.g. an
8-chunk backfill) blocks EVERYTHING behind it, including hourly texting jobs
(bit us 8/26 — 7pm texts sat behind an ad_sales_board backfill until ~9pm).
Queue long backfills at night, or run them from the laptop directly.

**Scheduling anything time-critical on card_scheduler** → DON'T. Same
single-threaded problem, worse: a card only starts inside its
[time, time+20min grace] window, so any long-running earlier card that
swallows the window means the card silently never runs — no error, no
alert, data just stops (this took the stamper down 9/15–9/30 behind the
hours-long 7:50am ad_sales_board run). Time-critical daily jobs get a
STANDALONE LaunchAgent (pattern: `deploy/org_campaign_metrics.sh` +
`com.alphalete.org-campaign-metrics.plist` + an `install_<x>_agent`
registry entry, installed via `lucy rerun`); keep the card as a manual Run
button with its schedule stripped. Also: registering a card in the Report
Library is NOT enough — card_scheduler only fires ids that exist in the
day-orchestrator registry (schedule_config.json). Both, or it never runs.

**Long backfill chains** → one process per backfill. A second
tableau_session inside the same interpreter dies (TargetClosedError /
asyncio re-mint failure — 9/30). Chain separate `python -m` runs; never
loop backfills inside one script. And only ONE Campaign Log writer at a
time — upserts are read-merge-rewrite and concurrent writers lose rows.

**Deploy landed?** → never trust "push worked". Lucy 2's checkout must
actually pull (queue `update`, check the row result), or the next hourly
rebuild redraws the zone with OLD code and quietly reverts styling/geometry.
After any build.py deploy, verify one zone cell's format or the legend row
position on the live tab.

## 6. Verification checklist after ANY change

1. Rebuild the TEST copy; flip the picker through Carlos, Atef, Roshan,
   Khalil, MJ, and one UNMAPPED manager (zone must render fully / partially /
   empty respectively). For roster/zone changes, also render with the SCI
   roster (`RECRUITING_ROSTER_JSON=deploy/sci-roster.json`) and flip one SCI
   owner (e.g. Jackie) — that roster has no captainship and no CAMPAIGN_ONLY.
2. Check one graded row's chips against its goal by hand (VALUE math).
3. Type a number into a manual WK cell and a violet goal on the TEST copy →
   confirm it lands in Campaign Log and the formula restores. (On live, the
   next hourly wipe is the real test that typed data survives.)
4. Run the stamper `--only <campaign>` dry and read the tuple printout —
   watch for `labels not found` / `no ... column` / `pull failed` lines.
5. After deploy: confirm Lucy 2's `update` row says done, then after the next
   :05 rebuild confirm the zone still carries your change.

## 7. Incident / adjustment log

- **2026-08-23** — Initial build. Architecture chosen specifically because the
  hourly wipe destroyed anything placed on the tab directly (first design
  reality; everything data-driven since).
- **2026-08-23** — MT label drift: "New Internet" vs "New Internet Sales" et
  al.; six b2b product rows skipped until the map carried both spellings.
- **2026-08-23** — Carlos churn showed **375.0%**: naive crosstab parse took
  the 'Activated SPE/SP' count row instead of the 'Churn Rate' subrow. Fixed
  with subrow-aware matching + switched to the ALLTEAMCHURN custom view.
- **2026-08-23** — Zone-moved guard demoted from SystemExit to loud warning:
  dying after the wipe would blank the whole dashboard.
- **2026-08-23** — Round-2 restyle after Carlos review: everything centered,
  data bolded, harder rules, screenshot placeholder bands added to b2b;
  full-history backfills run (BOX agent stalled on the session lock; finished
  by hand — 34 wks all owners, Max from 3/08).
- **2026-08-23** — MT date-header row reads "8/23" (no year) under
  FORMATTED_VALUE → week detection rewritten to read row-2 serials.
- **2026-08-26** — Lucy 2 queue congestion: an 8-chunk ad_sales_board backfill
  queued at 6:49pm held the 7pm text_dispositions jobs ~2h (single-threaded
  poller). Lesson recorded above: schedule long backfills off-hours.
- **2026-09-07** — Captainship Dashboard found IN THE DRIVE TRASH (30-day
  fuse to permanent deletion) while the stamper still MT-copied it daily —
  trashed Sheets keep answering the API, so nothing errored. Carlos's call:
  the org Focus Report is the captainship's home now. b2b blocks flipped
  from MT-copy to COMPUTED (`pull_b2b.collect_computed`: one current-week
  ORDERLOG export tallied for all 13 managers at once + the activation/churn
  crosstabs read once for everyone — activation + churn now refresh daily
  for the owners, which the MT copy never did). Manual TEAM rows + goals no
  longer emitted at all: typed on the org sheet, Goal Sync owns them. The
  two NATIONAL rows froze at their last stamped values (follow-up: wire a
  tracker source). Campaign Log history untouched (upserts never delete).
  `captainship_boards` STILL writes the trashed workbook's MT tabs + the 11
  owner boards every morning — retiring that is the agreed next step, done
  deliberately, not in this change.
- **2026-09-07 (later)** — **Counting rule changed (Carlos): only what the
  D2D1 tracker counts is a sale** — NEW INTERNET + WIRELESS + AIR/AWB
  (`captainship_boards.config.COUNTED_PRODUCTS`). VOICE / TABLET-WEARABLE /
  VIDEO / UPGRADE INTERNET units in the ORDERLOG no longer count toward
  Total Apps, Sales per Rep, seller headcount, or rank — on the org computed
  blocks AND the captainship boards' parser (day cells, WeekData, Here
  marks: a tablet-only day no longer credits the rep). VoIP Line Count still
  sums from every row. Campaign Log history WE 1/04–9/06 re-stamped under
  the new rule (`backfill_counted_rule.py`; sales-count slots only — the
  CRU/ABP/BYOD % history, activation/churn, nationals, TEAM rows and goals
  were left as stored). Board WeekData HISTORY was NOT recomputed — boards
  count the new way from 9/8 forward.
- **2026-09-30** — **The daily stamper had silently never been on a working
  schedule.** Carlos reported missing prior weeks; the Campaign Log stopped
  at WE 9/20 for everyone. Two stacked causes: (1) the 8:30am Report-Library
  card's id wasn't in the day-orchestrator registry until 9/14, so
  card_scheduler never fired it — every stamp 8/23→9/14 was actually manual;
  (2) after registration it STILL never fired, because card_scheduler is
  single-threaded and the 7:50am ad_sales_board card now runs for HOURS
  (9/30: 7:50am→2:04pm), so the 8:30 slot's 20-minute grace window expired
  every morning. WE 9/21–9/27 was lost. FIX: standalone LaunchAgent
  `com.alphalete.org-campaign-metrics` (daily 8:30am CT,
  `deploy/org_campaign_metrics.sh` --write, Slack alert on failure,
  installed via `lucy rerun install_org_campaign_metrics_agent`); the card
  survives as a manual Run button only (schedule stripped — captainship
  precedent). Data repaired the same day: WE 9/27 b2b restamped for all 14
  owners from a fresh ORDERLOG window pull; Nicolas Lujan's history
  backfilled (his first order-log week is genuinely WE 8/30); BOX/NDS missed
  weeks re-pulled. The rolling quality rates (activation/churn/acceptance)
  for the lost week are unrecoverable as always — they accrue live only.
- **2026-09-30** — KNOWN GAP (accepted): WE 9/27's secondary BOX slots
  (rep counts, ELE/Gas, kWh) and NDS AIR split are blank — the mini's
  Tableau crosstab downloads currently die at Download.save_as (fresh
  process, warm session — laptop-specific; Lucy 2's identical pulls work).
  Core production for 9/27 IS there (b2b full, BOX/NDS sales + SPR). To
  close the gap: registry-register the backfill scripts and run them via
  `lucy rerun` on Lucy 2.
- **2026-09-30** — Sequential backfills in ONE process crash after the first:
  the second `tableau_session` in the same interpreter dies
  (TargetClosedError / "Playwright Sync API inside asyncio loop" on the
  re-mint). Run each backfill as its OWN process — a shell chain of separate
  `python -m` invocations is fine; sharing one interpreter is not.
- **2026-10-02** — **Captainship split: the system now spans two workbooks**
  (`1a51e1bc0`). 15 captainship-only owners moved to the SCI Recruiting
  Dashboard (`1aWWdtMtv1ivZa8fv10cbEzJJUNrO7h9YA8fVvfiRqlg`, a Drive copy of
  the Alphalete book with its own Campaign Log + Goal Sync copy), roster in
  `deploy/sci-roster.json` via `RECRUITING_ROSTER_JSON`; roster.py
  `CAPTAINSHIP = []`; Carlos/Atef stay Alphalete ("in both → org wins").
  Every wrapper (funnel hourly, indeed, ad sales, stamper) gained an SCI
  pass; `recruiting_chain.sh` step cap 2400s → 3600s; new manual handle
  `sci_recruiting` (not the stamper). `ACTIVE_GROUPS`: group pickers only
  offer non-empty groups, stale picks fall back to Org. `layout.py` NOT
  changed — the one manager map is stamped into both books.
- **2026-10-02** — First SCI build 400'd at `requests[345]`: inverted
  captainship-box range on the Goals tab with 0 captainship people. Guarded
  with `if _CAP_PART:` (`957746383`). One false "drift" notice from the
  copied Daily Log guard stamp, expected once.
- **2026-10-03** — `ORG_LABEL` + `BOARD_GROUPS` moved into roster config
  (`b04a12d00`); SCI picker label "Owners"; Luke Baldwin, Adrian Sarabia,
  David Pisikian, Cruz Venegas added to the SCI org (Luke's team as its own
  board group). None mapped in `MANAGER_CAMPAIGN`. Cruz's office (22442)
  failed the AppStream switch → oid blanked for discovery (`95e1fd406`).
- **2026-10-05** — Monday b2b "failure" every week: empty today-only ORDERLOG
  (200, 1 byte) raised. Now "no sales yet" on Mondays only (`2f22c79b9`).
- **2026-10-05** — Sunday sales never reached the closed week. Mondays now
  re-stamp the previous Mon–Sun count slots (`14b547742`).
- **2026-10-05** — Incident stayed open after a clean re-run: no run manifest
  (`verify` null). `run.py` now writes one on `--write` runs (`b9009f1ea`).
- **2026-10-05** — One Sheets ReadTimeout killed a `--write` re-run after all
  three Tableau pulls (~17 min lost). `sheet._get` retries reads
  (`44d82f247`).
- **2026-10-05** — BOX "Rank on the Tracker" went missing: tracker crosstab
  gained a grouping row. Header now found by column names (`6f297c430`).
- **2026-10-05** — `ad_plan_mirror.gs` installed into the bound Goal Sync
  project (`48f4c0533`, + UrlFetch scope). Doesn't touch the zone. Which
  book's project: read as Alphalete, not stated.
- **2026-10-12** — Monday 200/1B, 200/1B, then a 500 hid the empty case; b2b
  pull raised, SCI pass stamped no b2b values. `_fetch_csv` now raises the
  remembered 200-tiny answer; `run.py --ssid` added and the alert names a
  per-pass rerun, since a bare rerun could only fix Alphalete (`7301d9e15`).
- **2026-10-12** — Incident key changed to `standalone-org_campaign_metrics`
  so a clean re-run auto-closes the ticket (`a7a8e5008`).
- **2026-10-19** — Cruz Venegas removed from `sci-roster.json`: blank office
  id made every SCI pass fail discovery (`1bf265a85`). Not in `layout.py`, so
  no zone effect.
- **2026-10-31** — NDS low-metrics rows missing: the Tableau view split "Low Metrics Owner"
  into "- All Time" / "- Last Week"; the truncated log hid it. Full log line +
  rename fallback (`f4b32d2a3`), then pinned to "Low Metrics Owner - Last
  Week" (`bd6e237d5`). Same day: queue reruns (Alphalete + `--ssid`) both
  showed the NDS miss before the fix; one rerun hit a Sheets ReadTimeout;
  three reruns came back "orphaned" (a later logdump showed one finished
  exit 0).
- **2026-11-03** — Scheduled 8:30 run died on a Sheets `ReadTimeoutError`;
  the manual rerun was orphaned.
- **2026-11-04** — Pass 1 died on a read timeout but the alert showed the
  clean SCI pass's tail. `PASS1_LINES` slicing (`9fe147b36`, committed 11/05).
- **2026-11-20** — 8:30 run died with `KeyError 'sheets'` (429 body read as
  data). Fail-closed reads via `_get_json` + 429 backoff so a failed read
  can never be treated as an empty Campaign Log (`2ded0f7f2`).
- **2026-11-21** — Stamper had failed 5 of 8 mornings (11/14, 15, 17, 20, 21)
  on the ~9:00 Campaign Log read. 60s timeout, 5 tries, dropped pooled
  connections + longer backoff, fresh Sheets session after Tableau
  (`82e865a55`).
- **2026-11-24** — Still failed 11/24 (~08:54–09:02). Wrapper now retries a
  failed pass once after 20 min (`646d227d6`). Same commit: BOX order log's
  new "Owner & Office" dropdown (opened on Roshan for Raf's login) is forced
  to (All) + Apply, strict-confirmed.
- **2026-11-25** — b2b `ORDERLOG.csv` direct URL started returning another
  worksheet; `_fetch_csv` goes through the crosstab download (`1fa44345d`).
- **2026-11-29** — README catch-up (this update). Live check: zone at A30 /
  color key A76 in both books, layout rows byte-identical, newest week WE
  11/29 for every computed manager in both. Found: history split by picker
  between the two Campaign Logs; goals diverged per book; Carlos's b2b block
  near-empty (WE 10/18, then every week since WE 11/08 — he sells NDS now).

## 8. Still open / future wiring

- **This README's daily updater** (`focus-report-readme-daily-update`) fires
  every night and its run history says "succeeded", but it has not changed
  this file since 9/30. The 11/28 run's transcript ends at its first Bash
  call with "Request interrupted by user for tool use" (most runs last ~49
  min), which looks like a tool-permission prompt nobody answered — not
  confirmed. Likely fix: run the task once by hand and approve its tools.
  Open until a dated auto-update shows up here.
- **Carlos's campaign mapping**: `layout.py` still maps him `b2b_att`, but
  other systems treat him as NDS since 11/22; his b2b production slots are
  empty for WE 10/18 and every week since WE 11/08. Remap to `nds` (or leave) — Carlos's call.
- **Unmapped SCI owners**: Noah Dubale (by design), Alexander Badawi, Stefan
  Cameron, Luke Baldwin, Adrian Sarabia, David Pisikian show an empty zone.
  Confirm whether any should get a `MANAGER_CAMPAIGN` entry.
- **SCI Goal Sync**: confirm the SCI book's bound Goal Sync project works
  (typed WK/goal edits survive the hourly wipe there).
- **Split history**: the 12 owners' pre-WE 10/04 rows exist only in the SCI
  Campaign Log, though the 9/30 restamp wrote WE 9/27 into Alphalete. No
  commit records pruning; whether this was deliberate or a pre-`2ded0f7f2`
  read-fail-then-rewrite is unknown. Harmless while they're off the
  Alphalete picker.
- **Run manifest with two passes**: unknown whether the SCI pass's manifest
  replaces the Alphalete one (same report id).
- **Late retry effectiveness**: not yet confirmed from Lucy 2 logs
  (`output/logs/org-campaign-metrics-*.log`) that the 11/24 retry has
  rescued a failing morning.
- `schedule_config.json` `reports.org_campaign_metrics._note` still describes
  the Alphalete book only (cosmetic).

- **Screenshot bands** (b2b blocks): placeholders only. Real wiring needs
  per-manager hosted PNGs (b2b_metrics `sales_metrics` images) + an
  `=IMAGE(INDEX(...))` lookup rendered by build.py — static images can't live
  on a picker-driven tab. Unchanged as of 11/29 — the SCI book's zone shows
  the same "(screenshot lands here…)" placeholders.
- Day cells in the zone are empty by design (weekly v1); the order logs could
  feed them later.
- BOX "Reps in DNQ tier / 1 sale away" and Khalil's NDS captain volume-tier
  row were scoped out of v1 — data-only additions when wanted.
- TEST copy `1aq6A9NXkajZlJoF2jHA7JYOaQ8TJ9GmfebDKyqQpSjk` still in Drive —
  trash after Carlos confirms, or keep as the standing test bed.
