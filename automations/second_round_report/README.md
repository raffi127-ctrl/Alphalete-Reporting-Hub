# Second round report, and the ApplicantStream calendar tools beside it

`run.py` is the 2nd rounds + new starts report, AT&T vs Verizon, off the Vantura Daily Update (its docstring has the rules). The rest of this folder drives ApplicantStream through Lucy 2's session. Each tool is a flag on the report, queued with `lucy rerun second_round_report ...`, and writes what it found to a tab of the control sheet because a queue result cell holds about 470 characters.

## The by-leader page (`--view leaders`, a page of the Morning Reports PDF, every day; Sundays since 2026-12-20)

- **By month, under the leaders' tables (Carlos, 2026-12-19: "a table for all the months of the year that show offered/accepted % and new starts scheduled/showed % ... Separate by att and Verizon. Box and b2b can both count under att"):** `months.py`, whose docstring has the rules. The last twelve months, so December shows the year and January does not start empty. Team = the row's campaign, not the interviewer's board: NDS, B2B ATT, Box, Just Energy and BASE = AT&T (the last two on Carlos's yes the same day). A campaign not on that list is in neither column and is counted in the log. Colours compare with the office's goals on the Recruiting Dashboard's Goals tab. It started on top and moved the same day: "add the months table below the last 4 weeks tables". If the table cannot be built the leaders above it still go out.
- **Last 4 weeks:** "New starts scheduled" counts only start days that have already come, through yesterday. A start day nobody has marked yet (Showed To CR / CR No Show) is held out of it for the rest of that week, so a late Daily Update never reads as a day of no-shows.
- **Next 3 weeks (Carlos, 2026-12-19: "add columns for new starts scheduled we x. And always check the next three weeks"):** one column per Mon-Sun week, WE = its Sunday, counting everyone with a start day in it. Whoever backed out (Secondary Status "Declined Position") STAYS in the count, before the day and after it (Carlos, same day: "The people that backed out should still be in scheduled count"). ApplicantStream counts them the same way, so the two numbers should match.
- **A class later this week** (a Friday class seen on a Tuesday) gets its own column in front, "still to come", only when there is one. Nobody is ever in two columns or in none.
- An interviewer typed under a longer or shorter first name than the board's is folded into the board's line (`board_spelling`, display only: it never decides a team, because the evening pass for office 23536 goes by `team_of`).

## The flags

| Flag | Module | What it does | Tab it writes |
|---|---|---|---|
| `--appstream-pull --from D --through D` | `appstream_people.py` | READ-ONLY. Per-person lists behind office 11580's Retention Details (2nd rounds, offers, brought on board, new starts) | 2R AppStream Pull |
| `--calendar-probe --probe-office N --probe-goto "p=102;p=345"` | `calendar_probe.py` | READ-ONLY. Maps an office's pages: links, fields, buttons, page functions. Never clicks or submits | AS Calendar Probe |
| `--calendar-walk "step ;; step"` | `calendar_walk.py` | Scripted steps in office 23536 only, every request logged. Built for the dummy applicant; also used to read pages that load in pieces | AS Calendar Walk |
| `--calendar-add [--add-limit N]` | `calendar_add.py` | Puts the people on the 'AS Calendar Adds' tab on office 23536's calendar: second round today, then brought on board with their start date | AS Calendar Adds (status), AS Calendar Add Log |
| `--verizon-nightly [--nightly-day D] [--nightly-live]` | `verizon_nightly.py` | The evening pass. Reads the day's second rounds in office 11580 and plans the Verizon team's for office 23536. PLAN ONLY unless `--nightly-live`, which hands the plan to `--calendar-add` and `--calendar-doneby` | AS Nightly Plan (and AS Calendar Adds when live) |
| `--starts-showed D [--starts-live]` | `calendar_starts.py` | First day of training. Reads who office 11580's calendar marks as showed (read only there) and ticks Yes for the same starters in office 23536. PLAN ONLY unless `--starts-live`. Never ticks No | AS Starts Showed, AS Starts Log |
| `--calendar-doneby YYYY-MM-DD` | `calendar_add.py` | Fills Done By on that day's second-interview rows in office 23536 from the tab's "Done By" column: the one option whose text is that name, never a near miss | AS Calendar Adds (column N), AS Calendar Add Log |

## Why the calendar tools exist (Carlos, 2026-12-06)

Nicolas Murrugarra has his own ApplicantStream office (23536, High Value Acquisitions). Carlos wants the Verizon team's second rounds, and the people who start for Verizon, to show on that office's calendar, "without the applicant getting all the emails and text messages". The Verizon team is decided by the Daily Update's "2nd round" column against the Verizon Sales Board, never by ApplicantStream's Done By (some are marked under Carlos there on purpose).

## What the site allows

- No way to enter someone straight into the second round. The path is: Enter Apps Manually with "Send To Calendar?" (a first interview), Show Up = Yes, "Schedule 2nd", Show Up = Yes, "Bring on Board" with BOTH "3rd Interview?" and "On Board?" ticked.
- "Schedule 2nd" and the bring-on-board start date take today or later only. A second round cannot be backdated; Carlos: "Just put the second round as today, and just make sure the start date is correct."
- Never tick a Road Map campaign in the Bring on Board box: it enrolls the person and sends a welcome email.
- Once brought on board a person cannot be removed, only retired (Active list, the row's checkbox, "Retire") and edited from the Retired list.
- Done By only offers people whose Role is Leader on the office's brought-on-board list (Active list, "Edit Bring on Board Applicant"; the form will not save without a phone). The "+ Add leader" option eStream announced on 2026-12-04 is not on this classic calendar.
- Since 2026-12-06 office 23536 has First Day of Sales, Leader In Calendar and Show Offer Position on and Central time, matching office 11580: the calendar has five sections and the day-one people sit under First Day of Training.
- Office setting "Enable Fast Track Application" (off) would add a one-step button to the entry page. Not tried: it is a settings change.

## The evening pass (Carlos, 2026-12-06: "every single day at 8 pm ... look at the interviews that were conducted for Verizon and add them in for the day")

`--verizon-nightly` decides who goes on Nicolas's calendar each night:

- **Tonight:** a second round that showed today in office 11580 whose Done By is on the Verizon Sales Board. The "Second Interviews Showed Up" list has no Done By, so it is joined to "Total Second Interviews" on email, then phone, then name.
- **Late:** a second round of the last 7 days that the Daily Update gives to Verizon and that is not on the 'AS Calendar Adds' tab. This is how the ones marked under Carlos in ApplicantStream arrive, a day behind and dated the night they are entered.
- A second round under Carlos, or under nobody, waits for the Daily Update. One under an AT&T name is skipped.
- A start date (ApplicantStream's "Total New Starts Scheduled", else the Daily Update's orientation date) means the person is also brought on board. Without one the tab row ends as `2nd only`; on the night a start date appears the pass writes it on the row, sets Status to `retry`, and `--calendar-add` opens the calendar day in column O and brings them on board there.
- The start TIME is the one office 11580's calendar books that start for (its First Day of Training list on the start day; Carlos 12/7, after the first 14 all went in at 8:00 AM: "you should have scheduled them for the time they're scheduled for"). No time there yet means no start is entered that night: the row ends as `2nd only` and a later night brings the person on board. Never a guessed time.
- Nothing before `FIRST_NIGHT` is ever back-filled. Nobody already on the tab is entered again.
- Done By names differ between the two offices. The control sheet's 'AS Leaders' tab maps them (A: the name in office 11580 or the Daily Update, B: the name in 23536's Done By list); a name with no row is used as given, and a name the list does not offer is noted on the row and skipped, not guessed.

The tab gained column O "Calendar Day" for this; a blank one means 2026-12-06, the first batch.

## First day of training: who showed (Carlos, 2026-12-07: "check carlos' calendar and mark the ones as yes for the ones that are here. dont mark no for any yet")

`--starts-showed D` takes the 'AS Calendar Adds' rows whose Start Date is D and whose Status is `done`, and reads the First Day of Training list of that day in both offices. A starter office 11580 marks Yes, and office 23536 does not yet, is ticked Yes in 23536 (with `--starts-live`; `--add-limit 1` to do one and look). It never ticks No, never un-ticks, and never clicks anything in office 11580. A tick removes the row's "Reschedule First Day of Training" link, so a wrong start time has to be fixed before the Yes, not after.

## The rule that matters

Nothing may reach an applicant. `--calendar-add` reads the office's SMS and email template pages first and touches nobody unless every type is empty, enters a person once only, and ends the run at the first person who does not go through exactly like the dummy did. To resume a stopped row, set its Status to `retry` on the tab.

Names, phones and emails live only in the control sheet tabs. This repo is public: none go in here.
