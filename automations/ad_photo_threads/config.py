"""Where the ad photo threads read from.

The SPINE is the interviewers' sheet (ARS REPORT - R to Z): one row per
1st-round candidate with the date, the full name and the ad title. Slack only
supplies the screenshot — we find the candidate's name in the day's thread and
take the image(s) off that reply.

Each sheet tab pairs with one daily Slack thread. The thread is found by its
wording (a different interviewer posts it every day), never by who posted it.
"""
from __future__ import annotations

import re

from automations.shared.workbooks import ALL_IN_ONE_RAF

# ARS REPORT (5) - R to Z — shared with the runners' Sheets account 2026-09-21.
SHEET_ID = "16UruNs3bHGJ_pBvmD6T9KEqMAtDNNyuKArA_es6f0LE"

# #rafs-office-recruiting-11280 — where the 1st-round threads live.
SOURCE_CHANNEL_ID = "C0AUAS88FGW"

# Where the ad threads go live: #indeed-photos-rafs-local-office (Raf
# 2026-09-21: "lets move the post to the new channel I just made ... I don't
# like the recruiting channel getting so clogged up"). The 1st-rounds threads
# are still READ from SOURCE_CHANNEL_ID. The first night's posts in the old
# channel were taken out with `--retire-channel C0AUAS88FGW`.
LIVE_CHANNEL_ID = "C0C3LCLKZTN"   # now #indeed-photos-rafael-hidalgos-funnel-1-11280 (renamed 9/28)

# The scheduled tick posts nothing for days BEFORE this date (an explicit
# `--nightly --date` still runs). 2026-09-21: the first night in the new
# channel is posted by hand, so the tick can't race it and double-post; from
# 9/22 on the tick runs as usual. "" = never paused.
NIGHTLY_PAUSED_BEFORE = "2026-09-22"

# "Every day at the end of the day": the nightly agent ticks every 30 min and
# posts the day once it's past this time, in the OFFICE's zone (OFFICES
# below; the name says CT from when Rafael was the only office). The last
# 1st-round slot is 3:45 PM CT (Camila 2026-09-22) and the sheet is filled as they go; Raf
# 9/22: "to be safe lets do 4:30 local time of the pulling instead of 7:00pm".
# A shot posted after the pull is caught by the late-photo watch next nights.
# Days: POST_WEEKDAYS below.
POST_AFTER_CT = (16, 30)
# Mon–Fri (Raf 2026-09-23: "we don't do 1st rds on saturday").
POST_WEEKDAYS = {0, 1, 2, 3, 4}

# One thread per ad FOREVER, a new one only for a new ad (Raf 2026-09-23:
# "we don't need a new thread every week"). Its header still shows THIS
# week's % removed / avg stars. False = the old fresh-thread-every-week.
ONE_THREAD_PER_AD = True

# The first day the ad threads hold (every office was loaded from 9/14). The
# weekly layout's "Total stats for this ad" counts the sheet from here on, so
# the total matches what the thread shows.
THREADS_SINCE = "2026-09-14"

# Eve's by-hand pin fallback, from the 2026-09-21..09-25 window when Lucy's
# token had no pins:write: whenever a run opened new threads, Lucy DMd her the
# links to pin, plus last week's to unpin. `pins:write` landed 2026-09-25 and
# the threads pin themselves now, so this went quiet on its own -- a thread
# that pinned is never in the reminder. Kept because a pin Slack refuses (Lucy
# not in the channel, a workspace that revokes the scope) falls back here
# instead of silently leaving the channel unpinned.
# An ad with no 1st round in this many days is treated as no longer running,
# and its thread is unpinned -- so a channel's pins stay "the ads we're running
# now" instead of growing forever (Slack caps a channel at 100 pins). Calendar
# days (value below). It never deletes the thread -- the history stays in the
# channel, only the pin goes -- and the moment that ad produces a 1st round
# again the thread is pinned back (post.reconcile_pins).
# Live / closed mark on each thread's title (Maddie + Carlos 2026-10-20): an ad
# with a 1st round in the last LIVE_AD_DAYS gets "✅ " before its title, one
# without gets "❌ " (closed). 7 = Carlos's "doesn't get a 1st round Monday -
# Friday". Eve 10/20: every office ("all"); a set of keys narrows it again.
LIVE_AD_DAYS = 7
STATUS_MARK_OFFICES = "all"
# Was 21. Eve 10/20: only the ✅ threads stay pinned, so the channel's pins ARE
# the live ads (instead of a separate "Live ads" message lost among them).
# reconcile_pins keeps a pin while days <= STALE_PIN_DAYS = the ✅ rule.
STALE_PIN_DAYS = LIVE_AD_DAYS - 1


def marks_on(key: str) -> bool:
    """Does office `key` get the live/closed mark on its thread titles?"""
    return STATUS_MARK_OFFICES == "all" or key in STATUS_MARK_OFFICES

# Eve 10/21: after the evening post, the 1st rounds that landed on no thread
# (blank Ad Title, or an ad not on a title-only list) are said in the office's
# indeed-photos channel. Since 10/29: in ONE pinned "no ad" thread, and a blank
# title only after AppStream came up empty 3 evenings -- see unthreaded.py.
# Empty = off; "all" = every live office; a set of keys = just those.
UNTHREADED_OFFICES: object = "all"          # Eve 10/21: on, every live office


def unthreaded_on(key: str) -> bool:
    return UNTHREADED_OFFICES == "all" or key in UNTHREADED_OFFICES

# Eve 10/24: before that note, the nightly reads the ad off AppStream for the
# blank Ad Titles nothing else could fill (appstream_ads.py) -- once per
# candidate. Empty = off; "all" = every live office; a set of keys = just those.
APPSTREAM_ADS_OFFICES: object = "all"     # Eve 10/24: on, every live office (verified on Drew 10/24)


# Eve 11/4: names from a closed week whose ad turned up go into their thread on
# their own each evening (unthreaded.place_found). Eve saw the first batch 11/4;
# by hand: --place-orphans [--apply].
PLACE_ORPHANS_NIGHTLY = True
# Eve 11/4: AppStream gave these an ad, but Eve doesn't trust the match. They
# stay open in the no-ad thread until a person says. {"YYYY-MM-DD|name"}.
APPSTREAM_AD_REJECTED: set = set()
# Eve 11/5: a person answered in the no-ad thread (the interviewers' sheet is
# not ours to write). Wins over every lookup; the ad's thread is opened if it
# has none. {"YYYY-MM-DD|name in the sheet": ad}.
NO_AD_ANSWERS = {
    # Jairo, Camila 11/5.
    "2026-10-28|smyme theosmy": "Handshake / Brand Promotions Trainee",
    "2026-10-29|roydel castellanos": "Handshake / Brand Promotions Trainee",
    "2026-10-30|lara gurdikyan": "Handshake / Entry Level Assistant Manager",
    # Valeria, Camila 11/5.
    "2026-10-27|maria ludwig": "Handshake / Customer Acquisition Representative",
    # Jairo, Eve 11/9: the sheet's "Jose Colon" is "Javier Colon" in AppStream
    # (21270, Total First Interviews 11/4 4:00 PM, ad "AT&T Team Member").
    "2026-11-04|jose colon": "AT&T Team Member ? Miramar FL",
    # Khalil, Eve 11/9: the sheet's "Melida" (row with quotes, no last name,
    # 11/3 2:45 PM, Ludmila) is the one AppStream name in that slot not on the
    # tab (11901, Total First Interviews): Keegan Blackerby. Camila: "it could,
    # they hopped off before introducing themselves".
    '2026-11-03|"melida"': "Sales Leadership Trainee, Frisco, TX",
    # Colten, Eve 11/10: the sheet's "Sabrina Soria" typed "..., miami, fl" (no
    # Miami copy of that ad). AppStream 14733, Total First Interviews 11/5
    # 4:45 PM: the one Sabrina that day is "Sabrina Prada", ad "Bilingual Team
    # Member - AT&T" -- same as Virgilio Capote and Jorge Luis Dominguez that
    # day, both typed "? Homestead FL". So: the Homestead ad.
    "2026-11-05|sabrina soria": "Bilingual Team Member - AT&T ? Homestead FL",
    # Jamis, Camila 11/10: the 11/5 1st rounds AppStream (19592) has with a
    # blank ad.
    "2026-11-05|steve matthew": "Handshake / Entry Level Account Manager",
    "2026-11-05|mang pi": "Handshake / Marketing Assistant",
    "2026-11-05|alonzo johnson": "Handshake / Marketing Assistant",
    "2026-11-05|gecheng zhang": "Other(NLR Indeed)",
    "2026-11-05|sanaa hood": "Handshake / Marketing Assistant",
    "2026-11-05|uchral javkhlantugs": "Other(NLR Indeed)",
    "2026-11-05|heidi gerhardt": "Handshake / Marketing Assistant",
    "2026-11-05|luis almaraz": "Handshake / Marketing Assistant",
    "2026-11-05|alani jacob": "Handshake / Marketing Assistant",
    # Frank Matos, Eve 11/17: no ad anywhere -- AppStream 23221 (Total First
    # Interviews) has the Ad column blank (Lalson came from Monster, "Aptel
    # Flow - Monster"; Tranice from Indeed) and the 1st round thread says
    # "(Role not listed)". Eve: a catch-all thread, like Jamis' Other(NLR Indeed);
    # the Monster one joins Kash's Monster thread (Mariam Ade, 11/11).
    "2026-11-12|lalson latheef": "Aptel Flow - Monster",
    "2026-11-13|tranice gordon": "Other (no ad)",
    # Jairo, Eve 12/4: AppStream 21270 has her (2nd interview 12/4, booked
    # 12/2 by Daneisy) with Job Board "Indeed / Customer Experience
    # Representative"; the lookup found her on no call-list/1st-round row.
    "2026-12-02|tamaya wilson": "Indeed / Customer Experience Representative",
    # Jairo, Camila 11/11: the 11/6 1st rounds with a blank Ad Title (tab
    # `Jairo Ruiz` rows 4572/4574).
    "2026-11-06|aiden moore": "Entry Level Manager ? Miami FL",
    "2026-11-06|deaurius martinez": "AT&T Customer Service Associate (Paid Training) ? Pembroke Pines FL",
    # Kash, Camila 11/11 (AppStream screenshot, 11/6 1:00 PM, Denva Wade):
    # "Aptel Flow - Monster" -- the source, Ad (Subject Line) is blank.
    "2026-11-06|mariam ade": "Aptel Flow - Monster",
    # Colten, Eve 11/13: the sheet's "Amara" (11/9, Mafer D, no last name) is
    # the one Amara in AppStream 14733 Total First Interviews, weeks of 11/1
    # and 11/8: "Amara Simpson", ad "AT&T Management Associate, Pembroke
    # Pines, FL".
    "2026-11-09|amara": "AT&T Management Associate ? Pembroke Pines FL",
    # Isaiah, 11/18: the sheet's "Hemi Kumar-" (11/12, Francesca, tab `Isaiah
    # Revelle` row 2178) has a blank Ad Title, and AppStream 19717 has nobody
    # named Hemi or Kumar -- not on the call list (45 days back) nor in Total
    # First Interviews 11/12 +-1. No clue -> the catch-all thread, like
    # Tranice Gordon. The key keeps the sheet's trailing dash.
    "2026-11-12|hemi kumar-": "Other (no ad)",
    # Rashad, 11/18: three 11/12 1st rounds the OWNER ran himself (tab `Rashad
    # Reed` rows 1602-1604; every other 11/12 row is Leny's), Ad Title blank.
    # AppStream 23411 has none of them -- call list 45 days back nor Total
    # First Interviews 11/11-11/13. No clue -> the catch-all thread.
    "2026-11-12|carly ryan": "Other (no ad)",
    "2026-11-12|aldo rivero": "Other (no ad)",
    "2026-11-12|colson mcgee": "Other (no ad)",
    # Ryan, 11/23: "Kamryn Wood" (11/18, Belen, tab `Ryan McSpadden` row 1985)
    # jumped off the call -- Ad Title blank, the 3:15 slot in the 1st rounds
    # thread names no ad either, and AppStream 22820 gave up. No clue -> the
    # catch-all thread.
    "2026-11-18|kamryn wood": "Other (no ad)",
    # Jamis, 11/23: "Handshake / Marketing & Sales Assistant" (11/18, Naiara,
    # tab `Jamis Garay new` row 1834, same text in the 2:45 slot reply) --
    # typed once; the office's one Handshake marketing ad is "Handshake /
    # Marketing Assistant" (33 rows).
    "2026-11-18|zavien ratcliff": "Handshake / Marketing Assistant",
    # Salik, Camila 11/24: "Kimberly Thurman" (11/19, his Slack 1st round
    # thread) is AppStream's "Kimberly Thurmond" -- the one Kimberly that day,
    # ad "AT&T Retail Sales Associate" (spelling is why the lookup missed).
    "2026-11-19|kimberly thurman": "AT&T Retail Sales Associate",
    # Jamis, Camila 11/24: the 11/6 1st rounds (Perla, tab `Jamis Garay new`
    # rows 1637/1641) with Ad Title "?".
    "2026-11-06|trinity scott": "Other(NLR Indeed)",
    "2026-11-06|stephany martinez": "Other(NLR Indeed)",
    # Jairo, Camila 11/25: Ad Title "-----" (Jessica, tab `Jairo Ruiz` rows
    # 4644/4678/5087). "Indeed / Entry Level Sales Assistant (Immediate
    # Hire)" has no city -> the office's one copy, the Doral thread.
    "2026-11-09|mary garcia": "Entry Level Sales Assistant (Immediate Hire) ? Doral FL",
    "2026-11-10|enza morrone": "Entry Level Sales Assistant (Immediate Hire) ? Doral FL",
    "2026-11-19|ashley sanchez": "AT&T Sales Associate ? Miami FL",
    # Jacob Dover, Eve 11/26: "*1st Round Thread 11/23*" (Montana Taylor)
    # types names by ear, so no lookup matched. Call List tab (applicant
    # tracker), owner Jacob Dover, same ad for all four: Danyia Mayhue,
    # Kennedi Brownlee and Kim Waggoner (all 11/22 9:35 AM), Winnie Marchel
    # (11/23 8:28 AM). Grace Kurowski / Sandra Crawford: no match -> Camila.
    "2026-11-23|danyia maybe": "AT&T Retail Sales Associate, Bartlett, TN",
    "2026-11-23|kennedi brownie": "AT&T Retail Sales Associate, Bartlett, TN",
    "2026-11-23|kimberly wagner": "AT&T Retail Sales Associate, Bartlett, TN",
    "2026-11-23|winnie matches": "AT&T Retail Sales Associate, Bartlett, TN",
    # Jacob, Camila 11/30: Grace Kurowski came from Monster; "Sandra
    # Crawford" is Sandra Hale, the only Sandra that day.
    "2026-11-23|grace kurowski": "Aptel Flow - Monster",
    "2026-11-23|sandra crawford": "AT&T Retail Sales Associate, Bartlett, TN",
    # Frank, Camila 11/30 (his 1st rounds thread says "(Role not listed)").
    # No city given -> the city-less thread.
    "2026-11-23|myberli paul": "Entry Level Assistant Manager",
    "2026-11-24|samuel duarte": "AT&T Team Member (Full Time)",
    "2026-11-24|denita franklin": "AT&T Team Member (Full Time)",
    "2026-11-25|alpha barrie": "Entry Level Assistant Manager",
    "2026-11-25|charelle nelson": "Entry Level Assistant Manager",
    "2026-11-25|herlando allen": "AT&T Team Member (Full Time)",
    # Eve 11/30, no clue anywhere -> the catch-all thread. Call List has no
    # match, AppStream gave up, and the 1st rounds lines name no ad:
    # Maxamad 11/23 9:45 "(no job title on appstream)"; Salik 11/24 1:20pm
    # ":x: Reginald Snow//Retired"; Arike Abdul isn't in Tre's 11/24 thread
    # (sheet row 2497: "Hopped Off").
    "2026-11-23|james wright": "Other (no ad)",
    "2026-11-24|reginald snow": "Other (no ad)",
    "2026-11-24|arike abdul": "Other (no ad)",
    # Jairo, Camila 11/30: his interviewer leaves the Ad blank/"-----". No
    # city -> city-less threads (Indeed prefix dropped, like Mary Garcia).
    # Roscoe applied through Handshake, no ad named, and never interviewed
    # (removed from calendar, declined by email) -> "Other (no ad)" (Eve).
    "2026-11-20|sophia vazquez": "Junior Marketing Representative",
    "2026-11-20|tony pi": "AT&T Customer Experience Representative",
    "2026-11-23|roscoe parrish": "Other (no ad)",
    "2026-11-25|emanuel hernandez": "Entry Level Assistant Manager",
    "2026-11-25|dante melendez": "Aptel Flow - Monster",
    # Eve 12/4, Jacob 12/1: names typed by ear; the Call List (Jacob Dover)
    # has them as Kathryn Strube (applied 11/30) and Va'Shanti Pate (11/27).
    "2026-12-01|katie strubes": "Entry-Level Sales Associate, Cordova, TN",
    "2026-12-01|vanshanti pate": "AT&T Retail Sales Associate, Bartlett, TN",
    # Eve 12/4, from AppStream's 12/1 calendars. April Moore is April Eason
    # (aprilmoo73@, Call List: Horn Lake ad). Jean-Pierre is Eric Jean-Pierre
    # (Job Board "Handshake / Junior Marketing Representative"). Frank's three
    # say "Indeed / Entry Level Assistant Manager" -> Indeed prefix dropped,
    # no city -> city-less thread. Alan Silva: not found anywhere -> catch-all.
    "2026-12-01|april moore": "Account Representative - AT&T (Spanish), Horn Lake, MS",
    "2026-12-01|jean-pierre": "Handshake / Junior Marketing Representative",
    "2026-12-01|leo dessin": "Entry Level Assistant Manager",
    "2026-12-01|michael dellcioppia": "Entry Level Assistant Manager",
    "2026-12-01|liran birinbaum": "Entry Level Assistant Manager",
    "2026-12-01|alan silva": "Other (no ad)",
    # Eve 12/5, Hasan 11/27: AppStream 11/27 calendar (office 24337) has
    # Jordon Lacour with Job Board "NLR Indeed" -- no ad subject, so the
    # lookup came back empty. Same catch-all as Jamis' NLR Indeed rows.
    "2026-11-27|jordon lacour": "Other(NLR Indeed)",
    # Salik, Camila 12/7: Peyton Kirsh (12/2, ":x: ...//8th grade teacher
    # Schedule no", no ad in the thread or AppStream).
    "2026-12-02|peyton kirsh": "Event Sales & Marketing Assistant",
    # Frank, Camila 12/7: Jaden Mata (12/2, AppStream "(Role not listed)").
    # "Indeed / Entry Level Assistant Manager" -> same as Frank's 12/1 three.
    "2026-12-02|jaden mata": "Entry Level Assistant Manager",
    # Colten, Camila 12/7: Braulio Chuchuca (12/2, in neither of Colten's
    # funnels; blank title).
    "2026-12-02|braulio chuchuca": "Handshake / Entry Level Business Management",
    # Colten, Camila 12/7: Robert Mathis (12/3, no Ad Title in the sheet, not
    # found on AppStream).
    "2026-12-03|robert mathis": "Indeed / Wireless Sales Representative | Training Provided",
    # Jacob, no-ad 12/9: names typed by ear; the Call List (Jacob Dover) has
    # them as J'Aniuyah Harris (applied 12/2), Monee Adams and Tyisha Dennis
    # (both 12/6), all on the Bartlett ad.
    "2026-12-02|janiuyah harris": "AT&T Retail Sales Associate, Bartlett, TN",
    "2026-12-07|money adams": "AT&T Retail Sales Associate, Bartlett, TN",
    "2026-12-07|taisha dennis": "AT&T Retail Sales Associate, Bartlett, TN",
    # Eve 12/10: Ebonee Westley is Ebonee Crymes (Call List 12/2, Horn Lake
    # Spanish ad); Antonique Johnson from AppStream's 12/7 calendar, Job Board
    # "Handshake / Business Management Associate".
    "2026-12-02|ebonee westley": "Account Representative - AT&T (Spanish), Horn Lake, MS",
    "2026-12-07|antonique johnson": "Handshake / Business Management Associate",
    # Eve 12/10, AppStream 12/4 calendar: Amaya Lewis (Handshake). Kelly
    # Martie is Kelly Melka -- the only Kelly on Jacob's 12/4 calendar, and
    # the Call List has her applying 12/3 to the Bartlett ad.
    "2026-12-04|amaya lewis": "Handshake / Business Management Associate",
    "2026-12-04|kelly martie": "AT&T Retail Sales Associate, Bartlett, TN",
    # Jacob, Camila 12/10: Pierre Macon was a personal recruit (no resume
    # under his name) -> no ad. "Nick" (oil field quality control) is Nick
    # Nikroo, on the Cordova ad.
    "2026-12-02|pierre macon": "Other (no ad)",
    "2026-12-07|nick": "Entry-Level Sales Associate, Cordova, TN",
    # Colten, Eve 12/10: Ad Title blank in the sheet and in AppStream's Total
    # First Interviews (14733), but his 1st-round calendar row (12/7 10:45 AM,
    # booked by Clever Cal APT) has Job Board "Handshake / Entry Level
    # Business Management".
    "2026-12-07|nyle banks": "Handshake / Entry Level Business Management",
    # Kash, Eve 12/11: Lucia's 12/7 slot replies have first names only and no
    # "Job ad:" line until 12:30, so the AppStream lookup (needs first + last)
    # found nobody. AppStream 22177, Total First Interviews 12/7: each first
    # name is one person that day (the two Victorias are both on the Newark
    # ad). The 9am Adrian is Adrian Gutierrez: the 1pm one (Job ad: Sales
    # Representative) is Adrian Nunez, already placed. "Camden(Acie)" is Acie
    # Moyer.
    "2026-12-07|victoria": "AT&T Entry Level Associate ? Newark TX",   # Victoria Ortiz
    "2026-12-07|erik": "Entry Level Customer Associate - AT&T Sales ? Crowley TX",   # Erik De Hoyos
    "2026-12-07|lindsey": "AT&T Entry Level Associate ? Newark TX",   # Lindsey Hurd
    "2026-12-07|kaylee": "Entry Level Customer Associate - AT&T Sales ? Crowley TX",   # Kaylee Coffin
    "2026-12-07|adrian": "Client Service & Sales Associate (Spanish Needed) ? Fort Worth TX",   # Adrian Gutierrez
    "2026-12-07|alympia": "AT&T Sales Associate ? Fort Worth TX",   # Alympia Brooks
    "2026-12-07|kamryn": "AT&T Entry Level Associate ? Newark TX",   # Kamryn Haggard
    "2026-12-07|ashley": "AT&T Sales Associate ? Fort Worth TX",   # Ashley Mendez
    "2026-12-07|hero": "AT&T Sales Representative ? Benbrook TX",   # Hero Taliercio
    "2026-12-07|kizmet": "AT&T Enrollment Associate ? Fort Worth TX",   # Kizmet Williams
    "2026-12-07|kaeden": "AT&T Sales Representative ? Benbrook TX",   # Kaeden Estes
    "2026-12-07|xavier": "AT&T Sales Representative ? Benbrook TX",   # Xavier Alexander
    "2026-12-07|derick": "Client Service & Sales Associate (Spanish Needed) ? Fort Worth TX",   # Derick Montes
    "2026-12-07|marissa": "Entry Level Customer Associate - AT&T Sales ? Crowley TX",   # Marissa Petronella
    "2026-12-07|leticia": "Wireless Service Associate (Spanish Required) ? Fort Worth TX",   # Leticia Arguello
    "2026-12-07|coleton": "AT&T Sales Associate ? Fort Worth TX",   # Coleton Hudson
    "2026-12-07|craig": "AT&T Enrollment Associate ? Fort Worth TX",   # Craig Brower
    "2026-12-07|jalen": "AT&T Sales Associate ? Fort Worth TX",   # Jalen Johnson
    "2026-12-07|camden": "AT&T Entry Level Associate ? Newark TX",   # Acie Moyer
    "2026-12-07|eluid": "Wireless Service Associate (Spanish Required) ? Fort Worth TX",   # Eluid Arguelles
    "2026-12-07|zach": "AT&T Sales Representative ? Benbrook TX",   # Zachary Gibson
    # Salik, Eve 12/11: AppStream 21328 spells her "Nevaeh Grace Smith"
    # (Total First Interviews 12/8).
    "2026-12-08|neveah grace": "AT&T Sales Representative",
    # Kash 12/10: Lucia typed "Job ad: <Unknown>"; the one Edward in AppStream
    # 22177 that day is Edward Warren.
    "2026-12-10|edward": "Entry Level Customer Associate - AT&T Sales ? Crowley TX",
    # Kash, Eve 12/11: same for 12/9 (AppStream 22177, Total First Interviews
    # 12/9). Not "Marcus": two that day (Jordan, Enrollment FW; Johnson, Newark).
    "2026-12-09|ann": "AT&T Sales Representative ? Benbrook TX",   # Ann Duran
    "2026-12-09|david": "AT&T Entry Level Associate ? Newark TX",   # David Garcia
    "2026-12-09|larella": "AT&T Sales Associate ? Fort Worth TX",   # Larella Erb
    "2026-12-09|angelese": "AT&T Sales Representative ? Benbrook TX",   # Angelese Tucker
    "2026-12-09|shiloh": "AT&T Entry Level Associate ? Newark TX",   # Shiloh Meyer
    "2026-12-09|shannon": "Entry Level Customer Associate - AT&T Sales ? Crowley TX",   # Shannon Evins
    "2026-12-09|eugenia": "AT&T Enrollment Associate ? Denton TX",   # Eugenia Ocasio
    "2026-12-09|jessica": "Wireless Service Associate (Spanish Required) ? Fort Worth TX",   # Jessica Salazar
    "2026-12-09|dwight": "AT&T Entry Level Associate ? Newark TX",   # Dwight Ward
    "2026-12-09|alexander": "AT&T Entry Level Associate ? Newark TX",   # Alexander Broom
    "2026-12-09|james": "Entry Level Customer Associate - AT&T Sales ? Crowley TX",   # James Princeton
    "2026-12-09|muraguri": "AT&T Sales Associate ? Fort Worth TX",   # Muraguri Kariuki
    "2026-12-09|lauren": "AT&T Entry Level Associate ? Newark TX",   # Lauren Morgan
    "2026-12-09|philip": "AT&T Entry Level Associate ? Newark TX",   # Philip Diamond
}
# Eve 11/5: a person said this row is someone already on an ad thread under
# another name: it only comes off the no-ad list, never posted twice.
# {"YYYY-MM-DD|name in the sheet": the name they're posted under}.
NO_AD_SAME_PERSON = {
    # Jairo, Camila 11/5: both already in their thread with the real name.
    "2026-10-28|stacia joseph": "Lovelie Joseph Jonathas",
    "2026-10-29|juan rodriguez": "Juan Perdomo",
}
# Eve 11/5: Camila's team no longer does this office's 1st rounds: the no-ad
# thread tags the channel, not them. Aya.
NO_AD_TAG_CHANNEL = {"C0C3XGN68GJ"}


def appstream_ads_on(key: str) -> bool:
    return APPSTREAM_ADS_OFFICES == "all" or key in APPSTREAM_ADS_OFFICES

# 1st Round Audit (Rafael 10/22, email "1st rds - Aya"): every weekday evening,
# after AUDIT_AFTER on the office's clock, check that day's interviewers report
# (Qualify / Answer Call / Ad Title) and 1st-rounds thread (screenshot + ad
# title per candidate); say only what's missing -- see audit.py. Started with
# Aya, whose admin takes her 1st rounds over 10/23. A set of keys or "all".
# Aya OFF 10/28 (Camila: "we dont work with Aya anymore") -- no office on it.
AUDIT_OFFICES: object = set()
AUDIT_AFTER = (18, 0)
# Where it goes: "preview" = Eve's DM (with an all-clear too), or a channel id.
# Eve 10/22: live in #ars-recruiting-numbers (where the Late Join Audit goes),
# tagging Raf + Camila.
AUDIT_TO = "C0C42793AKS"
AUDIT_TAG: list = ["U045Z8N0ZQC", "U07FWSYP3NV"]   # Rafael Hidalgo, Camila Hornos


def audit_on(key: str) -> bool:
    return AUDIT_OFFICES == "all" or key in AUDIT_OFFICES

# Interviewer appearance check (Megan 12/1, see appearance.py): Lucy looks at
# the interviewer on the day's 1st-round screenshots and, if something is off,
# posts "you may want to talk to <interviewer> about their professional look"
# with their tile in #interviewers-compliance, one thread per office per week
# with a date line per day, like the Indeed ad threads (Eve 12/2:
# the channel instead of the group DM). Criteria: appearance_rules.md + the
# pictures in appearance_refs/ (Camila + Perla). On for the offices below
# (a set of office keys or "all").
# Eve 12/2: Raf first (funnel 2 no longer exists, Camila 12/2). Camila 12/4:
# every office on her coverage list (lista-oficinas 12/4, 34 offices; Oren
# Shezaf not wired yet). The last five are appearance-only (_APPEARANCE_ONLY).
APPEARANCE_OFFICES: object = {
    "rafael", "rafael_f3", "algemar", "atef", "carlos", "cody", "colten",
    "cyrus", "drew", "eveliz", "frank", "george", "hasan", "isaiah", "jairo",
    "jamis", "jose", "joshua", "khalil", "maxamad", "miguel", "nii", "omar",
    "rashad", "roshan", "ryan", "samuel", "vincent",
    "blue", "ellen", "jc", "joe_logan", "nicolas",
}
APPEARANCE_CHANNEL = "C0CNU2L4H98"   # #interviewers-compliance
# Tagged ONCE, on the message that opens each office's thread -- never on the
# warnings inside it (Eve 12/2).
APPEARANCE_TAG: list = ["U07R68ZGHT6", "U07FWSYP3NV"]   # Perla, Camila
# When it looks for new 1st-round screenshots, Central time (Eve 12/2).
APPEARANCE_SLOTS_CT = [(10, 15), (14, 15)]
# Interviewers Eve/Camila/Perla cleared by hand for a day: never posted for
# that day even if the model flags them. "office|YYYY-MM-DD|name".
APPEARANCE_CLEARED = {
    "rafael|2026-12-02|ludmila",   # Eve 12/2: hair + background were fine (AT&T globe behind her)
    "rafael|2026-12-02|violeta",   # Eve 12/3: shoulders are covered (dark top), not off-shoulder
    "nii|2026-12-07|lucia",        # Eve 12/7: AT&T globe shows above her head, official room
    "joshua|2026-12-07|nicole",    # Camila 12/8: official background, her Zoom is mirrored
}
# Standing exceptions, every day and every office (interviewers rotate):
# interviewer's full name -> rules never posted for her. Rule names are the 8
# of appearance_rules.md: skin, background, lighting, hair, face, clothes,
# name, framing. Other problems still get posted.
APPEARANCE_EXEMPT = {
    "emilia serrano": {"lighting"},   # Perla 12/10: her computer tints her green now and then
}
# Eve 12/8: instead of tuning the criteria forever, a ✅ on a warning in
# #interviewers-compliance = "she's fine": Lucy deletes that message from the
# thread on her next tick (every 15 min) and never posts her again that day
# for the same problem; a NEW one (other background at her 2nd interview) is. Only these people's ✅ count (an interviewer can't clear herself).
APPEARANCE_OK_EMOJI = ("white_check_mark", "heavy_check_mark", "+1")
APPEARANCE_APPROVERS = (
    "U07R68ZGHT6",   # Perla
    "U07FWSYP3NV",   # Camila
    "U088E2KJEV8",   # Eve
    "U04G5HJBGFN",   # Megan
    "U045Z8N0ZQC",   # Raf
)
# Eve 12/8: a DM to her every weekday at 10:30 CT, sent by the same Lucy 3
# tick (first tick at/after the time, once a day; skipped if the tick only
# catches up after APPEARANCE_REMINDER_UNTIL_CT, so it never lands late).
APPEARANCE_REMINDER_CT = (10, 30)
APPEARANCE_REMINDER_UNTIL_CT = (13, 0)
APPEARANCE_REMINDER_TEXT = "Revisá interviewers-compliance"
# One warning per interviewer per day at most (Eve 12/2: daily cadence).
APPEARANCE_QUIET_DAYS = 1


def appearance_on(key: str) -> bool:
    return APPEARANCE_OFFICES == "all" or key in APPEARANCE_OFFICES

# Threads that stay UNPINNED for good, {channel: {thread_ts}} -- the nightly
# pin pass never puts them back. Raf's funnels got their own channels
# 2026-09-28: these 9 threads in his original channel hold ONLY 2nd-funnel
# (23965) candidates, now reposted in #indeed-photos-rafael-hidalgos-funnel-2-
# 23965 (Eve: "despinnear los hilos que sean de funnel 2 y 3 del canal
# original"). Nothing is deleted; they stay in the channel as history.
NEVER_PIN = {
    "C0C3LCLKZTN": {     # #indeed-photos-rafael-hidalgos-funnel-1-11280
        "1790374959.057739",
        "1790286176.187119",
        "1790202283.500999",
        "1790042743.886049",
        "1790042733.551589",
        "1790042574.882689",
        "1790042560.829789",
        "1790042548.055569",
        "1790042487.094939",
    },
}

PIN_REMINDER_USER = "U088E2KJEV8"   # Evelyn Sobrino

# Each candidate line is labelled with the ApplicantStream it came from, BY
# NAME (Raf 2026-09-21: "label it with what the applicant stream is called,
# not the account number"). Names as ApplicantStream shows them (the same
# names Raf's recruiting to-do uses).
#
# ONE CHANNEL PER FUNNEL (Raf 2026-09-26: "can we have 3 channels for the 3
# different funnels"). Each funnel is its own entry in OFFICES below, so it
# gets its own channel, state and pins; the "rafael" entry is Funnel 1 only.
# Funnel 3 (24065) has had its own daily thread + tab since 9/21 (Camila
# 9/28); before that the three shared the Irving thread.
#
# sheet tab -> the daily Slack thread whose replies carry its screenshots.
#   "🦏 Alphalete (Irving) - September 18th- 1st Rounds 🦏"
#   "📱 2nd funnel IMessage Test - September 18th - 1st rounds 📱"
#   ":sparkles:*3rd funnel  - September 25 - 1st rounds*:sparkles:"
SOURCES = [
    {
        "office_id": "11280",
        "stream": "ALPHALETE MARKETING, INC.",
        "label": "Alphalete (Irving)",
        "tab": "Rafael Hidalgo",
        # 11/12 the thread says "Alphalete (Plano)" instead of "(Irving)".
        "thread_re": re.compile(r"alphalete\s*\((irving|plano)\).*1st\s*round", re.I),
    },
]
RAF_FUNNEL_2 = [
    {
        "office_id": "23965",
        "stream": "2nd Funnel iMessage Test",
        "label": "2nd funnel iMessage Test",
        "tab": "Raf Hidalgo 2nd funnel",
        "thread_re": re.compile(r"2nd\s*funnel.*1st\s*round", re.I),
    },
]
RAF_FUNNEL_3 = [
    {
        "office_id": "24065",
        "stream": "New Recruiter Test",
        "label": "3rd funnel",
        "tab": "Raf Hidalgo 3rd Funnel",
        "thread_re": re.compile(r"3rd\s*funnel.*1st\s*round", re.I),
    },
]

# EVERY OFFICE (Eve 2026-09-23): the same threads for each owner with a
# check mark on Raf's list, each into its own #indeed-photos-<owner>s-office
# channel (created 9/23, Lucy + Lucy Reporting invited). One entry per office:
# where its 1st rounds are read (ARS REPORT workbook + tab, the office's
# recruiting channel + the daily thread's wording) and where its ad threads go.
# The Rafael globals above ARE the "rafael" entry; `use(office)` points them
# at another office for one pass, so collect/post read the right one.
#
# `tz`: each office posts at 4:30 PM ITS local time (Eve 9/23), until the
# owners say otherwise. Rafael stays on Central (his "local time of the
# pulling", 9/22). None = look it up in office_tz (the zones table), Central
# if nobody has placed the office yet.
#
# `live`: False = manual runs only (`--office KEY`), the nightly tick skips it.
# New offices start False and go live after Eve checks the preview.
ARS_A_TO_C = "1BltgRTW_tm-Y0AlUIVxqHHqh3cpSUwWc5F1Ako01gVw"

OFFICES = [
    {
        "key": "rafael",
        "owner": "Rafael Hidalgo",
        "tz": "America/Chicago",
        "live": True,
        # Raf 10/9: 2nd round scheduled / showed / retention under each ad
        # (AppStream owner name in the tracker's 2R tab; second_rounds.py) and
        # the ad scorecard post (scorecard.py). Funnel 1 only for now.
        "second_rounds_owner": "Rafael Hidalgo",
        "scorecard": True,
        # Funnel picture (Raf 11/12): his tab's "Offered Positon" / "BOB" are
        # never filled (11/12: 0 of the last 500 rows) -> "-", not a fake 0.
        "scorecard_funnel_offers": False,
        # Raf 10/10: the scorecard also as a tab in his "All in One Local
        # Office - Raf" workbook, rewritten every weekday night.
        "scorecard_book": ALL_IN_ONE_RAF,
        # Maddie 10/12: ads replaced on Indeed, by the Monday of the week they
        # were replaced. They stay on the scorecard, grey and at the bottom.
        # A title Raf runs in two cities needs its city ("Title, City, ST"):
        # her "AT&T Sales Agent" = Arlington (last 1st round 10/6; McKinney
        # kept going). The Arabic one (Frisco, last 9/28) came back 10/7 as
        # "AT&T Wireless Associate (Arabic Required)".
        "scorecard_replaced": {"2026-10-05": [
            "AT&T Sales Agent, Arlington, TX",
            "Entry Level Associate (AT&T)",
            "AT&T Sales Agent (Arabic Required)",
            "Client Solutions Specialist - AT&T Services (Spanish Required)",
        ]},
        "sheet_id": SHEET_ID,
        "source_channel": SOURCE_CHANNEL_ID,
        "live_channel": LIVE_CHANNEL_ID,
        "paused_before": NIGHTLY_PAUSED_BEFORE,
        "sources": SOURCES,
    },
    # Raf's other two funnels: same sheet and recruiting channel, each into
    # its own channel (created by Eve 2026-09-28). Live since 9/28.
    {
        "key": "rafael_f2",
        "owner": "Rafael Hidalgo",
        "tz": "America/Chicago",
        # OFF 12/8 (Eve): 23965 became Algemar's El Paso office; nothing in
        # this tab since 11/4, not on ARS's coverage list, and the
        # #23965-2nd-funnel-algemar-kennel room was closed to Eve 12/8.
        "live": False,         # 9/28: backfilled + pinned, 0 loose
        "sheet_id": SHEET_ID,
        "source_channel": SOURCE_CHANNEL_ID,
        "live_channel": "C0C4VMBEU7P",     # #indeed-photos-rafael-hidalgos-funnel-2-23965
        "paused_before": "",
        "sources": RAF_FUNNEL_2,
    },
    {
        "key": "rafael_f3",
        "owner": "Rafael Hidalgo",
        "tz": "America/Chicago",
        "live": True,          # 9/28: backfilled + pinned, 0 loose
        "sheet_id": SHEET_ID,
        "live_channel": "C0C4UJHR2CB",     # #indeed-photos-rafael-hidalgos-funnel-3-24065
        "paused_before": "",
        "sources": RAF_FUNNEL_3,
        # Eve 12/8: from 10/26 Aldana posts ":sparkles:3rd funnel - December
        # 8th - 1st rounds" in #full-ai-test-rafael-hidalgo-25065-maria-q
        # (C0CBEDBFXM2), not Raf's room -- nothing was read since.
        "source_channel": ["C0CBEDBFXM2", SOURCE_CHANNEL_ID],
    },
    {
        # First office after Rafael (Eve 9/23). Daily thread in
        # #carlos-hidalgo-office-recruiting-11580:
        #   ":wolf:*ALPHALETE MARKETING - 1st ROUNDS - SEPTEMBER 23rd*:wolf:"
        "key": "carlos",
        "owner": "Carlos Hidalgo",
        "tz": None,
        "live": True,          # re-posted 9/23 night with the new title rule
        "sheet_id": ARS_A_TO_C,
        "source_channel": "C09L1S3MQ1E",
        "live_channel": "C0C3XGN541G",     # #indeed-photos-carlos-hidalgos-office
        "paused_before": "",
        "sources": [
            {
                "office_id": "11580",
                "stream": "ALPHALETE MARKETING",
                "label": "Alphalete Marketing",
                "tab": "Carlos Hidalgo",
                "thread_re": re.compile(r"alphalete\s*marketing.*1st\s*round", re.I),
            },
        ],
    },
]


# The rest of the offices with a check mark on Raf's list (Eve 9/23). Same
# shape as Carlos, one stream each: (key, owner, ARS workbook, tab, office id,
# company as ApplicantStream shows it, recruiting channel, indeed-photos
# channel, the daily thread's wording). They start not live: last week and
# this week are posted by hand first, then they go live.
# Rashad's regex is anchored at the start: an "EOD-ELEVATE ... 1st ROUNDS"
# recap is posted the evening after and must not be taken for the thread.
# His 1st rounds move to #23411-elevate-specialized-acquisitions-inc-rashad-reed
# from 9/24 (Raf 9/23), so both channels are read (collect.source_channels).
ARS_D_TO_I = "1U5GZyzuXmzeNRKDL8V_lvCpzEtpjxuy4LLCDT3gDKcQ"
ARS_J_TO_L = "1sq_0VY-y1kzcQ8SAOmqs4VLE_2bPSJpCLTFufcUtQW4"
ARS_M_TO_Q = "12zye9tduziss1w-EdZKkPJ2DE-dg-xB0aqvC2H3cLao"
ARS_R_TO_Z = SHEET_ID
SOUTH_SHORE = "13a1ACbG_F_r1g5D9Zny7fSixuolobwyEL1YQXu1WgJk"
SOUTH_SHORE_CLOSED = "1r4hjaI8T42cT9j7DGDjtmoX8dffGWVstllqUSqVLETM"

_MORE = [
    # Salik's 1st rounds moved to #salik-haque-office-recruiting-21328 from
    # 9/28 (old C05BPNNJGE7 renamed "dont use" 10/9); there the thread is
    # "Elite Prime Group - 28 of September - 1st rounds" through 10/19, then
    # "FIRST ROUND THREAD: 10/23" from 10/23. Both channels read (like Rashad).
    # ARS tab renamed "Salik Mallick" -> "Salik Malik".
    ("salik", "Salik Hammad", ARS_R_TO_Z, "Salik Malik", "21328", "Elite Prime Group",
     ["C0C1VT19BEX", "C05BPNNJGE7"], "C0C3RDDJ9MH",
     r"elite\s*prime\s*group.*1st\s*round|^\W*first\s*round\s*(interview\s*)?thread"),
    ("kash", "Kash Rai", ARS_J_TO_L, "Kash Rai", "22177", "Palace Acquisitions Inc",
     "C08U6GCS7SB", "C0C3VMK0B1U", r"palace\s*acquisitions.*1st\s*round"),
    ("cyrus", "Cyrus Wade", ARS_A_TO_C, "Cyrus Wade", "22815", "Ambient Marketing",
     "C0AUC4PAF2A", "C0C3G969J2K", r"ambient\s*marketing.*1st\s*round"),
    ("aya", "Aya Al-Khafaji", ARS_A_TO_C, "Aya Al-Khafaji", "22992", "Indelible Marketing",
     "C0AU7GN2TJ7", "C0C3XGN68GJ", r"indelible\s*marketing.*1st\s*round"),
    ("rashad", "Rashad Reed", ARS_R_TO_Z, "Rashad Reed", "23411", "Elevate Specialized Acquisitions",
     # Maddie 12/7: since 10/27 the thread is "FIRST ROUND THREAD: 12/04"
     # (no company name) -- every photo since went "No screenshot".
     ["C0APEHLHDD2", "C0BEWHY5KQ9"], "C0C3XGN9K0S",
     r"^\W*elevate\s*specialized.*1st\s*round|^\W*first\s*round\s*(interview\s*)?thread"),
    ("haytham", "Haytham Nagi", ARS_D_TO_I, "Haytham Nagi", "22524", "Horizon Edge Alliance",
     # 11/13 on the thread is just "First rounds 11/23" (no "Horizon Edge").
     "C0AUUSCSEV7", "C0C4S176UQG", r"horizon\s*edge.*1st\s*round|^\W*first\s*rounds?\s+\d"),
    ("jacob", "Jacob Dover", ARS_J_TO_L, "Jacob Dover", "23607", "Rockstarworld Incorporated",
     # Maddie 11/24: from 11/23 a new interviewer runs Jacob's 1st rounds as
     # "*1st Round Thread 11/23*" (no company name). Anchored at the start so
     # Lucy's "1st Round Scorecards" posts never match.
     # 12/4 it became "*FIRST ROUND THREAD 12/4*" (spelled out) -- nothing read
     # since 12/1 until the channel audit caught it 12/8.
     "C0B9N1WDBB8", "C0C3VMKLZGE",
     r"rockstarworld.*1st\s*round|^\W*(1st|first)\s*round\s*thread"),
    ("khalil", "Khalil Mansour", ARS_J_TO_L, "Khalil Mansour", "11901", "Ever Forward Marketing",
     "C0AUKHN120L", "C0C4S17G62U", r"ever\s*forward.*1st\s*round"),
    ("isaiah", "Isaiah Revelle", ARS_D_TO_I, "Isaiah Revelle", "19717", "Legacy Acquisitions Inc",
     "C0AU0G0K2DD", "C0C3XGP0ZEE", r"legacy\s*acquisitions.*1st\s*round"),
    ("maxamad", "Maxamad Aden", ARS_M_TO_Q, "Max Aden", "23066", "Maximal Management",
     "C0AH5G7SY66", "C0C3ZJ7F1FT", r"maximal\s*management.*1st\s*round"),
    ("atef", "Atef Choudhury", ARS_A_TO_C, "Atef Choudhury", "23467", "Domin8 Acquisitions (Denver)",
     "C0B85KRS5FU", "C0C3G97KHFH", r"domin8.*1st\s*round"),
    ("roshan", "Roshan Amin Ahmad", ARS_R_TO_Z, "Roshan Ahmad", "19833", "Sapphire Marketing",
     "C0AUUT7JH33", "C0C41A9G6JG", r"sapphire\s*marketing.*1st\s*round"),
    ("ryan", "Ryan McSpadden", ARS_R_TO_Z, "Ryan McSpadden", "22820", "Highline Management Team",
     "C0794R5TLG5", "C0C3G97JN1M", r"highline\s*management.*1st\s*round"),
    # Raf 9/30: Nii's office too, Nicole (NLR) in the channel. Daily thread
    # "*NEXT HORIZON GROUP* *- 1st ROUNDS - September 28th*". The office's own
    # #nii-teiko-tagoe-office (C0BMETPJT70) is metrics only, not this.
    ("nii", "Nii Tagoe", ARS_M_TO_Q, "Nii Teiko", "23275", "Next Horizon Group, Inc.",
     "C0AVA8LSGLQ", "C0C5KNZ424T", r"next\s*horizon.*1st\s*round"),
    # SOUTH SHORE | PROFITS - Report (New), same folder as the ARS books (Eve
    # 9/23). Drew's live tab is " Drew Tepper New" -- leading space and all;
    # his old "Drew Tepper" tab stopped in September. Samuel, Jose and Colten
    # post a "FIRST ROUND THREAD: 09/23 please post photo, ..." thread; Jose's
    # started 9/22 (nothing posted before). Joseph Delgado's tab has no Ad
    # Title column and no rows since 9/14, so he isn't here yet.
    # Drew's 1st rounds moved to #drew-tepper-recruiting-22583 (C0C532LA6JY,
    # Eve 10/8); the old C0AUKGJAX8C answers channel_not_found since ~9/26 and
    # nothing posted after 9/25. Only the new one is read: the old days are
    # already in the threads (redo_channel keeps them, --since 2026-09-28).
    ("drew", "Drew Tepper", SOUTH_SHORE, " Drew Tepper New", "22583", "Precision Management",
     "C0C532LA6JY", "C0C3XGN1W9G", r"(precision\s*management|drew|tepper).*1st\s*round"),
    # Samuel 10/21: 1st rounds moved to #samuel-acay-recruiting after 10/16
    # (#samuel-acays-office-recruiting-23751 C0BHAAAKASJ had 0 posts 10/20).
    ("samuel", "Samuel Acay", SOUTH_SHORE, "Samuel Acay", "23751", "Samuel Acay",
     "C0C6YEBS550", "C0C3G96BU6B", r"first\s*round\s*thread"),
    ("jose", "Jose Velasquez", SOUTH_SHORE, "José Velasquez", "22434", "Jose Velasquez",
     "C0AU9JBCJGK", "C0C3ZJ7FNDP", r"first\s*round\s*thread"),
    ("colten", "Colten Wright", SOUTH_SHORE, "Colten Wright", "14733", "Colten Wright",
     "C0AUAPMEF37", "C0C3ZJ7FTH7", r"first\s*round\s*thread"),
    # Eveliz Wright (Eve 10/5): her own recruiting room
    # #eveliz-wright-office-recruiting-18404 started 10/1 with the same
    # "FIRST ROUND THREAD: mm/dd" thread as Colten; interviewers Diana,
    # Romina, Lucia F. (ARS). Photos channel created by Eve 10/5.
    # Camila 10/29: the room moved to #18404-south-shore-consulting-group-inc-
    # eveliz-wright (C0C8MSC33S6) -- its FIRST ROUND THREADs start 10/27; the
    # old C0C5TPWLR2R's last one is 10/26. Both read (like Rashad), so the
    # weekly re-post keeps the days still in the old room.
    ("eveliz", "Eveliz Wright", SOUTH_SHORE, "Eveliz Wright", "18404", "Eveliz Wright",
     ["C0C8MSC33S6", "C0C5TPWLR2R"], "C0C6VCLRAUS", r"first\s*round\s*thread"),
    # Jamis Garay (Carlos 10/6). Naiara posts ":m:*MIDSPIRE - 1st ROUNDS -
    # 10/05*" in #jamis-office every day; the "*EOD REPORT - 10/05*" that
    # follows doesn't match. Photos channel created 10/6.
    ("jamis", "Jamis Garay", ARS_J_TO_L, "Jamis Garay new", "19592", "Midspire Inc",
     "C0AJNRR4ZC7", "C0C7637NV42", r"midspire.*1st\s*round"),
    # Jairo Ruiz (Drew's org) and George Delgado (Colten's), Colten asked via
    # Camila 10/8. Both South Shore tabs with Ad Title; both recruiting rooms
    # post the same "FIRST ROUND THREAD: mm/dd" thread as Colten (Jairo's
    # since 10/2, George's since 10/6). Photos channels created by Eve 10/8.
    ("jairo", "Jairo Ruiz", SOUTH_SHORE, "Jairo Ruiz", "21270", "Profits Management, Inc.",
     "C0C69Q2QWF4", "C0C7T8SMSSJ", r"first\s*round\s*thread"),
    # Eve 12/8: from 10/27 Mafer posts the FIRST ROUND THREAD in
    # #22477-skyline-elite-inc-george-delgado (C0CBZ93BHE0); the old room's
    # last one is 10/26. Both read (like Rashad) so old weeks stay whole.
    ("george", "George Delgado", SOUTH_SHORE, "George Delgado", "22477", "Skyline Elite, Inc.",
     ["C0CBZ93BHE0", "C0C81LUN0KS"], "C0C7X614BPB", r"first\s*round\s*thread"),
    # Omar Mohammad (Camila 10/19), office in Dearborn MI. Interviewers post
    # "*KALKAN MARKETING - 10/08 - 1st Rounds*" every day since 10/7; the
    # "KALKAN MARKETING - EOD - INTERVIEWERS REPORT" after doesn't match.
    # Photos channel #indeed-photos-omar-mohammads-office created 10/19 (Lucy +
    # Lucy Reporting invited).
    # AppStream 24232 since 2026-11-06: eStream closed 24153 on 11/4.
    ("omar", "Omar Mohammad", ARS_M_TO_Q, "Omar Mohammad", "24232", "Kalkan Marketing",
     # 11/06: the team posts 1st Rounds in #24232-kalkan-marketing-inc-omar-mohamad now
     "C0CEZ64FYM6", "C0C9X8Y56R5", r"kalkan\s*marketing\s*-\s*\d.*1st\s*round"),
    # Cody Cannon (Maddie 10/19), Corpus Christi TX. Lucia posts
    # "*AEON - October 19th - 1st rounds*" in his recruiting room every day
    # (since 8/31); the "*AEON* *EOD - 10/16 - Interviewers Daily Report*"
    # after doesn't match. ARS A to C, tab "Cody Cannon". Photos channel created
    # by Eve 10/19 (Lucy Reporting invited).
    ("cody", "Cody Cannon", ARS_A_TO_C, "Cody Cannon", "21151", "Aeon Specialized Consulting, Inc",
     "C0ATYN2L73R", "C0CAFPXAFB4", r"aeon\s*-.*1st\s*round"),
    # Eve 2026-10-21: five more. Daily threads (Slack, 10/21):
    #   Luke     ":top:*FIRST ROUND THREAD- Takeoff Enterprises -  10/21*:top:"
    #            (his "Recordings 1st round" thread doesn't match)
    #   Mercy    ":carousel_horse:*MERCEL MANAGEMENT - 1ST ROUNDS - OCTOBER 21th*"
    #   Jennifer ":melon:*FIGSPIRE MANAGEMENT - 1ST ROUNDS - OCTOBER 21th*:melon:"
    #   Miguel, Joshua  "FIRST ROUND THREAD: 10/20"
    # Their "EOD - INTERVIEWER'S REPORT" recaps don't match. Miguel's tab has
    # no Ad Title yet (first rows 10/21), so his threads start once it does.
    ("luke", "Luke Baldwin", ARS_J_TO_L, "Luke Baldwin", "20958", "Takeoff Enterprises",
     "C0AUUSV77TK", "C0CAXGDTJ67", r"first\s*round\s*thread\W*takeoff"),
    ("mercy", "Mercy Ohiokhai", ARS_M_TO_Q, "Mercy Ohiokhai", "23888", "Mercel Management",
     "C0BLZTZKDDE", "C0CBY4RSE2U", r"mercel\s*management.*1st\s*round"),
    ("jennifer", "Jennifer Figueroa", ARS_J_TO_L, "Jennifer Figueroa", "23132", "Figspire Management",
     "C0AU0G3M2NT", "C0CAXGF4B43", r"figspire\s*management.*1st\s*round"),
    ("miguel", "Miguel Zaragoza", ARS_M_TO_Q, "Miguel Zaragoza", "24145", "Nobilis Marketing Group",
     "C0C74FUGXP0", "C0CB7E7TRJ8", r"first\s*round\s*thread"),
    ("joshua", "Joshua Ghorbani", ARS_J_TO_L, "Joshua Ghorbani", "24119", "First Harvest Sales Group",
     "C0C6AMLDQBY", "C0CB5L73R17", r"first\s*round\s*thread"),
    # Valeria Tristan (Colten 10/22), Altura Marketing, Tampa. Her tab lives in
    # SOUTH SHORE | PROFITS - Report (Closed) -- still filled daily despite the
    # name -- but has NO Ad Title column; Ana (in-house) types the ad in each
    # Slack line ("Devin Hyatt – AT&T Team Member – YES – 1:15 – ..."), from
    # 10/15 on. So her people come from Slack (_ROWS_FROM_SLACK). Channel
    # renamed altura-recruiting -> valeria-recruiting 10/19.
    ("valeria", "Valeria Tristan", SOUTH_SHORE_CLOSED, "VALERIA TRISTAN", "22850", "Altura Marketing",
     "C0C70G1ENPK", "C0CBCMWCDL6", r"first\s*round\s*thread"),
    # Frank Matos (Camila 10/29), Peak Management, Boca Raton / Tamarac FL.
    # #frank-matos-recruiting posts "*Peak Management* - *First Round Thread*
    # 10/16", then "FIRST ROUND THREAD: 10/19" from 10/19 on; the "EOD ...
    # INTERVIEWERS' REPORT" recap doesn't match. South Shore tab "Frank Matos".
    # Photos channel #indeed-photos-frank-matos-office created 10/29.
    ("frank", "Frank Matos", SOUTH_SHORE, "Frank Matos", "23221", "Peak Management, Inc.",
     "C0C6BT2CZT3", "C0CDEFEARRS", r"first\s*round\s*thread"),
    # Hasan Salame (Camila 11/2), Ascend Elite Marketing, Waco TX. 1st rounds
    # started 11/3; #24279-hasans-funnel posts "*Ascend Elite Marketing -
    # November - 3rd 1st Round*" (the "EOD ... Interviewers Daily Report" recap
    # does not match). Photos channel created by Eve 11/2.
    # HIS OWN APPSTREAM SINCE 11/29 (Megan 12/01: "this is his new recruiting
    # channel since he got his own app stream account"): office 24337, and the
    # daily "Ascend Elite Marketing - 1st rounds" thread moved to
    # #24337-ascend-elite-marketing-inc-hasan-salame (C0CMLPE743G, a Slack
    # Connect channel owned by aptel -- READ only here, nothing posts to it).
    # The old #24279-hasans-funnel (C0CAZ17H5NF) answers channel_not_found,
    # which is what stopped his 12/01 evening post. Photos channel unchanged.
    ("hasan", "Hasan Salame", ARS_D_TO_I, "Hasan Salame", "24337", "Ascend Elite Marketing",
     "C0CMLPE743G", "C0CF59TUGBA", r"ascend\s*elite.*1st\s*round"),
    # Tre Mitchell (Mission III Management, Houston): Raf asked 11/13. Daily
    # thread "MISSION III MANAGEMENT - 1st Rounds - November 13" in his
    # recruiting channel; ARS R-Z tab "Tre Mitchell". Photos go to
    # #indeed-photos-tre-mitchells-office (created 11/13, both Lucys in).
    # 12/9 the thread was titled just "WEDNESDY 12/9" (typo and all) and the
    # audit called the office paused: a post that is ONLY a weekday + date
    # counts too. Lucy's own "1st Round Scorecards — ... — Mon 11/30" and the
    # "End of Day Report" don't match (they carry other words).
    ("tre", "Tre Mitchell", ARS_R_TO_Z, "Tre Mitchell", "21182", "Mission III Management",
     "C0AUG0B5SKC", "C0CHK69GCSE",
     r"mission\s*iii\s*management.*1st\s*round"
     r"|^\W*(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\W*\d{1,2}/\d{1,2}(?:/\d{2,4})?\W*$"),
    # Algemar Kennel (Se7en Summit Acquisitions, El Paso TX): Maddie asked
    # 11/16. Daily thread "*SE7EN SUMMIT ACQUISITIONS - November 12th - 1st
    # Rounds*" in #aglemar-kennel-recruiting from 11/11 (the "EOD - 11/13 -
    # SE7EN SUMMIT ACQUISITIONS" recap doesn't match). AppStream 23965 (Raf's
    # old funnel, renamed "Algemar Kennel El Paso"). Photos channel
    # #indeed-photos-algemar-kennels-office created by Eve 11/6.
    ("algemar", "Algemar Kennel", ARS_A_TO_C, "Algemar Kennel", "23965", "Se7en Summit Acquisitions",
     "C0CPJ333UQ7", "C0CGFV9U6DN",   # room moved 12/7 to #24362-algemar-kennel-24362 (Eve 12/9); was C0CFLK9MK4H
     r"se7en\s*summit.*1st\s*round"),
    # Vincent Dodson (Maddie 11/16), Relevant Specialized Connections, Lubbock
    # TX. Daily thread ":zap:*RELEVANT SPECIALIZED CONNECTIONS- 1st ROUNDS -
    # NOVEMBER 16TH*:zap:" in #24290-vincent-s-funnel-rafael-hidalgo since
    # 11/10; the "EOD-RELEVANT ... 1st ROUNDS" recap carries the same words, so
    # it is ruled out. ARS R-Z tab "Vincent Dodson" (Angela). AppStream: his
    # own 24332 (from 2026-12-11; he moved off Raf's "Vincent's Funnel" 24290
    # around 11/29). Photos channel created by Eve 11/11.
    ("vincent", "Vincent Dodson", ARS_R_TO_Z, "Vincent Dodson", "24332", "Relevant Specialized Connections",
     # Recruiting room moved 11/23 to #24332-relevant-specialized-connections-
     # inc-vincent-dodson (Eve 11/24); the old C0CDETE7Z61 is gone.
     "C0CGSERGH9T", "C0CGVRSGKMX", r"^(?!.*\beod\b).*relevant\s*specialized.*1st\s*round"),
]

# Zones the office_tz table (knocks, by owner name) can't place, cross-checked
# 9/23 against office_metrics.OFFICE_TIMEZONES (ownerville addresses) and the
# cities in each office's own ad titles. Everyone else comes from office_tz.
_TZ = {
    "salik": "America/Chicago",        # Houston TX since Oct (was Southfield, MI; knocks spells him "Salik Mallick")
    "samuel": "America/New_York",      # ads: Orlando / Kissimmee / Ocoee, FL
    "eveliz": "America/New_York",      # South Shore, Miami (her Eco sign-up)
    "atef": "America/Denver",          # ads: Denver / Lakewood / Aurora, CO
    "roshan": "America/Chicago",       # ads: Houston / League City, TX
    "ryan": "America/Chicago",         # ads: Arlington / Plano / Dallas, TX
    "jairo": "America/New_York",       # ads: Miami / Kendall Lakes, FL
    "george": "America/New_York",      # ads: Fort Myers / Lehigh Acres, FL
    "omar": "America/Detroit",         # ads: Dearborn, MI (slots in EST)
    "luke": "America/Los_Angeles",     # ads: Palo Alto / Santa Clara / Sunnyvale, CA
    "valeria": "America/New_York",     # Altura Marketing, Tampa FL
    "frank": "America/New_York",       # ads: Boca Raton / Tamarac / Coral Springs, FL
    "hasan": "America/Chicago",        # Waco, TX (OFFICES INFO GENERAL: CST)
    "tre": "America/Chicago",          # Houston, TX (Mission III)
    "algemar": "America/Denver",       # El Paso, TX (Mountain; slots in MST)
    "vincent": "America/Chicago",      # Lubbock, TX (Central)
}

# Offices whose channel is loaded 9/14 onward, checked and pinned; the rest
# wait (Eve 9/23: last week, then this week, pin, THEN go live).
_LIVE = {
    "haytham",                         # 9/24 00:30 CT: 11 threads, 0 loose
    "colten",                          # 9/24 11:30 CT: 23 threads, 0 loose
    "jacob",                           # 9/24 11:30 CT: 11 threads, 0 loose
    "khalil",                          # 9/24 11:10 CT: 24 threads, 0 loose
    "isaiah",                          # 9/24 12:00 CT: 19 threads, 0 loose
    "maxamad",                         # 9/24: 3 threads, 0 loose
    "atef",                            # 9/24: 10 threads, 0 loose
    "roshan",                          # 9/24: 6 threads, 0 loose
    "ryan",                            # 9/24: 8 threads, 0 loose
    "jose",                            # 9/24: 12 threads (9/22-9/23 only; no shots before), 0 loose
    "rashad",                          # 9/24: 6 threads, 0 loose (reads both his channels)
    "salik",                           # 9/25: re-posted overnight, 19 threads, 0 loose, Eastern
    "kash",                            # 9/25: re-posted overnight, 9 threads, 0 loose
    "drew",                            # 9/25: 19 threads, 0 loose, Eastern
    "samuel",                          # 9/25: 11 threads, 0 loose, Eastern
    "cyrus",                           # 9/25: re-posted, 9 threads, 0 loose
    "aya",                             # 9/25: re-posted, 9 threads, 0 loose, Eastern
    "nii",                             # 9/30: 9/14-9/30 loaded, 17 threads, 0 loose, Eastern
    "eveliz",                          # 10/5: 10/1-10/2 loaded, 8 threads pinned, 0 loose, Eastern
    "jamis",                           # 10/6: 9/14-10/5 loaded, 15 threads pinned, 0 loose
    "jairo",                           # 10/8: 10/5-10/8 loaded, 24 threads pinned, 0 loose, Eastern
    "george",                          # 10/8: 10/7-10/8 loaded, 6 threads pinned, 0 loose, Eastern
    "valeria",                         # 10/22: 10/15-10/22 loaded from Slack rows, 5 threads, 29 photos, Eastern
    "luke",                            # 10/22: loaded, marks on (7 live, 8 closed)
    "mercy",                           # 10/22: loaded, marks on (5 live, 3 closed)
    # "jennifer" OFF 11/25: recruiting room C0AU0G3M2NT deleted (channel_not_found
    # for Lucy too), #23132-figspire-management-inc-jennifer-figueroa archived, and
    # Eve told her photos channel 11/24 it is no longer posting. Every nightly
    # pass failed (10x on 11/24). Back on = new room id in OFFICES + this line.
    "joshua",                          # 10/22: 10/1-10/22 loaded, 9 threads, 60 photos, marks on
    "omar",                            # 10/19: 10/7-10/19 loaded from Lucy 1, 9 threads, Eastern
    "frank",                           # 10/29: 10/1-10/29 loaded from Lucy 1, Eastern (Eve: "dejalo corriendo diario")
    "hasan",                           # 11/3: 11/3 loaded from Lucy 1, 1 thread, 22 photos, 0 loose, Central
    "tre",                             # 11/13: 10/1-11/13 loaded from Lucy 1, 20 threads (8 open pinned), 0 loose, Central
    "cody",                            # 11/16: loaded 10/19 but never switched on (Maddie: no pictures since), Central
    "algemar",                         # 11/16: 11/11-11/16 loaded from Lucy 1, 4 threads pinned, 0 loose, Mountain
    "vincent",                         # 11/16: live from 11/17 (load 11/10-11/16 queued on Lucy 1), Central
}

# Spellings an office confirmed are one ad, {typed title: the ad's title}.
# Colten 9/24 (Valeria, his live ad list): each of these titles runs in ONE
# city, so the copy typed without the city is that ad. "Entry Level Assistant
# Manager" runs in Doral AND Princeton (Valeria 9/24): the city-less copy can't
# be told apart, so Eve 9/24 folded all three into ONE thread.
_ALIASES = {
    # Kash, Eve 12/11: Lucia's "Job ad:" lines carry no city. Each of these
    # runs in ONE city (AppStream 22177, Total First Interviews 12/7-12/8), so
    # the city-less copy is that ad's thread. Not "AT&T Enrollment Associate":
    # it runs in Fort Worth AND Denton.
    "kash": {
        "AT&T Sales Representative": "AT&T Sales Representative ? Benbrook TX",
        "AT&T Entry Level Associate": "AT&T Entry Level Associate ? Newark TX",
        "AT&T Sales Associate": "AT&T Sales Associate ? Fort Worth TX",
        "Entry Level Customer Associate - AT&T Sales":
            "Entry Level Customer Associate - AT&T Sales ? Crowley TX",
        "Entry Level Customer Associate": "Entry Level Customer Associate - AT&T Sales ? Crowley TX",
        "Client Service & Sales Associate (Spanish Needed)":
            "Client Service & Sales Associate (Spanish Needed) ? Fort Worth TX",
        "Wireless Service Associate (Spanish Required)":
            "Wireless Service Associate (Spanish Required) ? Fort Worth TX",
    },
    # Eve 12/8: Elexa's typo "Customer Accoutn rep, Houston tx" (Jacob Baba,
    # 12/7) opened a 1-person thread; it's the "Customer Account
    # Representative" ad (Houston), so it goes in that thread.
    "tre": {
        "Customer Accoutn Representative, Houston tx": "Customer Account Representative",
        "Customer Accoutn rep, Houston tx": "Customer Account Representative",
    },
    # Eve 11/4: Jamea Robinson's AppStream ad has a city; Valeria's channel only
    # has the city-less thread for it. It goes there, no thread of its own.
    "valeria": {
        "AT&T Representative, Brandon, FL": "AT&T Representative",
    },
    # Eve 11/3: "(Bilingual/Spanish)" with no city (Daniel Williams 10/28, Jada
    # Overton 10/9; Camila named it too) goes in the existing city-less
    # "(Bilingual Spanish Required)" thread, never a thread of its own.
    "haytham": {
        "AT&T Retail Associate (Bilingual/Spanish)": "AT&T Retail Associate (Bilingual Spanish Required)",
    },
    # Jamis, Camila 11/24: Andrew Emerson (11/19, row 1855) came from Handshake
    # ("Marketing & Sales Assistant" = the office's one Handshake marketing
    # ad), not the "B2B Sales Associate Evanston IL" typed in his row later.
    "jamis": {
        "B2B Sales Associate Evanston IL": "Handshake / Marketing Assistant",
    },
    # Eve 10/19: every Omar ad gets its thread, even one seen 1-2 times (an
    # alias target counts as a confirmed ad). Broken pastes shown fixed.
    "omar": {
        "AT&T Retail Sales Associate": "AT&T Retail Sales Associate",
        "T&T Sales Agent": "AT&T Sales Agent",
        "Entry Level Sales Representative -AT&T": "Entry Level Sales Representative – AT&T",
        "Entry Level AT&T Team Member": "Entry Level AT&T Team Member",
        "E ntry Level Assistant Manager ?  Sales (Span ish Preferred)": "Entry Level Assistant Manager – Sales (Spanish Preferred)",
    },
    "colten": {
        "AT&T Brand Representative": "AT&T Brand Representative – Cutler Bay FL",
        "AT&T Sales Agent": "AT&T Sales Agent – Miami FL",
        "AT&T Sales Associate (Spanish Required)": "AT&T Sales Associate (Spanish Required) – Miami FL",
        "Customer Sales Associate (Full-Time)": "Customer Sales Associate (Full-Time), Naranja, FL",
        "Customer Associate (AT&T)": "Urgently Hiring: Customer Associate (AT&T), Miami, FL",
        "Customer Associate": "Urgently Hiring: Customer Associate (AT&T), Miami, FL",
        "AT&T Customer Services Representative": "AT&T Customer Service Representative, Miami, FL",
        "Customer Service Representative": "AT&T Customer Service Representative, Miami, FL",
        "Entry Level Assistant Manager – Doral FL": "Entry Level Assistant Manager",
        "Entry Level Assistant Manager – Princeton FL": "Entry Level Assistant Manager",
    },
    # Khalil 9/25 (Maddie, his live ad list): Garland has ONE Wireless
    # Associate ad, "(Spanish)". The Retail Associate "3 locations" ad is
    # typed with and without "Bilingual": one ad, one thread.
    "khalil": {
        "AT&T Wireless Associate, Garland, TX": "AT&T Wireless Associate (Spanish), Garland, TX",
        "AT&T Wireless Associate(Spanish Required), Garland, TX": "AT&T Wireless Associate (Spanish), Garland, TX",
        "AT&T Wireless Associate (Spanish Required), Garland, TX": "AT&T Wireless Associate (Spanish), Garland, TX",
        "AT&T Retail Associate (Bilingual Spanish Required) – 3 locations": "AT&T Retail Associate (Spanish Required), 3 locations",
    },
    # Isaiah 9/25 (Maddie): Indeed ran these as ONE ad in 3 locations without
    # saying which city each person applied to, so the copy typed without a
    # city is the 3-locations ad. "AT&T Team Member" has no such ad: stays.
    "isaiah": {
        "AT&T Wireless Associate - Spanish Required": "AT&T Wireless Associate - Spanish Required – 3 locations",
        "Event Marketing & Sales Associate (Spanish Required)": "Event Marketing & Sales Associate (Spanish Required) – 3 locations",
    },
    # Drew 9/25 (Valeria, his live ad list): plain "AT&T Team Member" is the
    # Ocoee ad; Orlando's is "(Bilingual Required)". A title typed without its
    # city folds onto the one ad with that title (as Colten).
    "drew": {
        "AT&T Team Member": "AT&T Team Member – Ocoee FL",
        "AT&T Team Member (Bilingual Required) – Orlando FL": "AT&T Team Member – Orlando FL",
        "Customer Service Representative": "AT&T Customer Service Representative – Alafaya FL",
        "Immediate Hiring: AT&T Customer Service Representative – Alafaya FL": "AT&T Customer Service Representative – Alafaya FL",
        "Customer Representative": "Customer Representative – Casselberry FL",
    },
    # Salik 9/25 (Maddie, his live ad list): from 9/22 on the interviewers
    # stopped typing the city, and the city-less rows start after the older
    # city (Hazel Park, Ferndale) stopped, so each is the ONE live ad with that
    # title. Left alone: "AT&T Sales Agent" (live in Southfield AND Southgate),
    # "Entry Level Account Representative" (no longer live), "AT&T Retail
    # Sales Rep" (not on the list).
    # Gone 11/17: Salik moved to Houston in October (Maddie 10/21, 10/26: "titles
    # haven't changed since Detroit", 8 Houston ads) -- the city-less titles get
    # their own threads now, not the old Michigan ones.
    # Eveliz 10/14 (Valeria, her live ad list): the interviewers paste titles
    # with broken spacing ("C ustomer ...", "Spanish/En glish") -- same ad as
    # the clean one -- and AT&T Assistant / Sales Assistant with extras.
    "eveliz": {
        "C ustomer Account Representative ? Spanish/En glish": "Customer Account Representative – Spanish/English",
        "C ustomer Account Representative ? Spanish/En glish.": "Customer Account Representative – Spanish/English",
        "Customer Account Representative ? Spanish/En glish": "Customer Account Representative – Spanish/English",
        "E ntry Level AT&T Associate ? Spanish/English": "Entry Level AT&T Associate – Spanish/English",
        "E ntry Level Account Associate ? Spanish/Engl ish": "Entry Level Account Associate – Spanish/English",
        "A T&T Account Representative ? Spanish/Englis h": "AT&T Account Representative – Spanish/English",
        "B ilingual Customer Sales Representative ? Sp anish/English": "Bilingual Customer Sales Representative – Spanish/English",
        "Urgently Hiring: AT&T Assistant": "AT&T Assistant",
        "AT&T Assistant (Full time)": "AT&T Assistant",
        "AT&T Assistant SPanish only ?.": "AT&T Assistant",
        "AT&T Assistant Interview": "AT&T Assistant",
        "Sales Assistant (ATT)": "Sales Assistant (AT&T)",
        "Sales Assitant (AT&T)": "Sales Assistant (AT&T)",
        "Associate (Training Provided)": "AT&T Associate (Training Provided)",
        "Bilingual Customer Sales Representative Spanish?English": "Bilingual Customer Sales Representative – Spanish/English",
        # On her list but typed only twice in October: listed so it counts.
        "Entry Level Wireless Associate": "Entry Level Wireless Associate",
        # Valeria 10/14 11:40 updated list: two new ads, listed so they count
        # from their first row.
        "Entry Level Sales Associate": "Entry Level Sales Associate",
        "Customer Success Associate": "Customer Success Associate",
    },
}

# Offices that want ONE thread per ad title, city left out, and only for the
# ads on their list: {office: {title shown: [phrases that mean that ad]}}.
# A sheet row belongs to the ad whose phrase it contains (whole words,
# brackets ignored), longest phrase first; a row on no listed ad gets no
# thread. Carlos 10/2 in #indeed-photos-khalil-mansours-office: "a thread of
# the screenshots from an ad just based on the title and not taking into
# account the location ... for the whole month of september", with a
# screenshot of Khalil's live ads ("if theres two of the same one we only
# need one thread"). A new ad Khalil starts needs a line here.
_TITLE_ONLY = {
    "khalil": {
        "AT&T Retail Associate - Sales (Spanish Required)": ["retail associate sales spanish required"],
        "Wireless Service Associate (Spanish Needed)": ["wireless service associate"],
        "AT&T Sales Representative (Spanish Required)": ["at&t sales representative spanish required"],
        "Sales Leadership Trainee": ["sales leadership trainee"],
        "Outside Sales Representative (Spanish Required)": ["outside sales representative spanish required"],
        "Event Marketing and Sales Assistant (Spanish Required)": ["event marketing and sales assistant"],
        "Entry Level Assistant Manager (Spanish Required)": ["entry level assistant manager"],
        # 10/21: Garland also typed without "AT&T" (or as "T&T"). Not a bare
        # "wireless associate": that would pull in the Bilingual Euless ad.
        "AT&T Wireless Associate (Spanish)": ["at&t wireless associate spanish",
                                              "wireless associate spanish"],
        "Entry Level Sales Manager": ["entry level sales manager"],
        "Entry Level Account Manager (Spanish Required)": ["entry level account manager"],
        # Maddie 10/21: the Dallas + Frisco ad (typed in the sheet since 10/7).
        "AT&T Retail Representative": ["at&t retail representative"],
        # Carlos 10/21: the Denton ad (no "Spanish"), typed since 10/8; the
        # "(Spanish Required)" rows keep their own thread (longest phrase wins).
        "AT&T Sales Representative": ["at&t sales representative"],
    },
}

# The tick skips an office's days before this date (an explicit `--nightly
# --date` still posts). Khalil 10/2: his channel is re-posted 9/1 -> 10/2
# from the queue in day order; the 4:30 tick posting 10/2 in the middle would
# land it above September.
_PAUSED_BEFORE = {"khalil": "2026-10-03",
                  # 11/16: the 11/10-11/16 load is still running; the tick starts 11/17.
                  "vincent": "2026-11-17"}

# Offices whose 1st rounds are read off the Slack thread alone, not the sheet
# (collect.slack_rows): one reply per candidate, "Name – Ad – YES – 1:15 –
# :star:x4". Valeria 10/22: her tab has no Ad Title and its dates don't line
# up with the threads (Cathrin Farag: Slack 10/12, sheet 10/15).
# Salik 11/17 (Maddie): his tab left the R-Z sheet in October (new
# interviewers, nothing posted since 10/5); the rows are the "//" / "||" lines
# in his FIRST ROUND (INTERVIEW) THREAD (collect.multi_slack_rows).
# Aya + Haytham (Camila 11/24): interviews went in-house, their tabs stopped
# (Aya 11/2, Haytham 11/12); the ad is on each line after "job ad" / "Job
# Title:" (collect.labeled_slack_rows).
_ROWS_FROM_SLACK = {"valeria", "salik", "aya", "haytham"}
# First day read off Slack: Salik's older threads (another format) went out
# from the sheet already, and read as Slack rows they're junk ("ASAP" ads).
_SLACK_ROWS_SINCE = {"salik": "2026-10-23", "aya": "2026-11-02",
                     # 11/12-11/13 lines have no "Job Title:" label.
                     "haytham": "2026-11-16", "jacob": "2026-11-23"}
# Sheet rows PLUS the "Name//job//:star:3//ASAP//schedule yes" lines of the
# Slack thread (collect.multi_slack_rows) from _SLACK_ROWS_SINCE on, for people
# the sheet doesn't have that day. Jacob 11/24 (Maddie): a new interviewer took
# his 1st rounds 11/23 ("*1st Round Thread 11/23*") and types nobody in his ARS
# tab -- the lines carry no ad, so the Call List / AppStream fill it; the sheet
# stays the source for the ads his threads already run.
_SLACK_ROWS_TOO = {"jacob"}
# Kash 12/7 (Maddie): in-house since 11/6, ARS tab empty since. Lucia posts
# one reply per time slot, first names only ("9am / Kaylee:white_check_mark:
# notes / ..."), and from 12/7 adds a "Job ad: <title>" line
# (collect.slot_slack_rows). A day counts only once its thread has a Job ad
# line, so nothing posts until she starts -- no switch to flip.
_SLOT_REPLIES = {"kash"}
_ROWS_FROM_SLACK |= _SLOT_REPLIES
_SLACK_ROWS_SINCE["kash"] = "2026-12-07"
# Tre 12/8 (Tre + Raf, Indeed photos thread): in-house since 12/1 (Elexa), his
# ARS tab stops 11/30. Sheet rows stay the source up to then (they made his ad
# threads); from 12/1 the "Name: notes :white_check_mark:2:star:. Ad, City Tx"
# lines of the daily thread (collect.colon_slack_rows). No ad typed -> the
# Call List / AppStream fill it, as for Jacob.
_COLON_ROWS = {"tre"}
_SLACK_ROWS_TOO |= _COLON_ROWS
_SLACK_ROWS_SINCE["tre"] = "2026-12-01"
# Tre 12/10 (Eve): from 12/9 Tre runs the 1st rounds himself and his thread
# replies are just the slot time + the Zoom screenshot ("2pm", "2:40", no
# names). On a day whose thread has no named lines at all, each "time +
# photo" reply gets the people AppStream had booked at that time (Weekly
# Calendar, read-only; no-shows left out). Their ad comes from the Call List
# / AppStream as for any blank title. Pass/fail and stars aren't in AppStream:
# they post as ❔ and stay out of the week's % removed.
# Dry run 12/10 on Lucy 1: 25 people for 12/9's slots, each with a photo.
# LIVE from 12/10 (Eve: "prendelo"). run.py --slots-from-appstream still turns
# it on for a _SLOTS_TRIAL_OFFICES office that isn't live yet.
_SLOTS_FROM_APPSTREAM = {"tre"}
_SLOTS_TRIAL_OFFICES: set = set()

# Colten 10/10 asked for the Ad Scorecard for his funnel and Eveliz's; Raf
# 10/11: "put it in his all in one". One tab each in Maud's "All In One -
# Colten/Eveliz", rewritten every weekday night. Eve 10/11: the Friday post
# too, in each one's own indeed-photos channel, tagging the owner. 2nd rounds come from their interviewers' own columns
# (second_rounds.from_sheet): their AppStream offices (14733 / 18404) aren't
# in applicant_tracker's 2R sync. Scorecard only -- the threads don't change.
ALL_IN_ONE_COLTEN_EVELIZ = "1pavl-LA-wqsH3-scimTsqfSwPVPZGzXuWoo3ilAZO3w"
_SCORECARD_TABS = {
    "colten": {"scorecard_book": ALL_IN_ONE_COLTEN_EVELIZ,
               "scorecard_tab": "Colten (D2D) - Ad Scorecard",
               "scorecard_seconds_from_sheet": True, "scorecard": True,
               "scorecard_tag": "U047M3AAN0G",
               # Valeria 10/12 (scorecard thread): the Assistant Manager ad
               # runs in Doral AND Princeton -- one row (see _ALIASES), both
               # cities in its City cell instead of a blank.
               "scorecard_cities": {"Entry Level Assistant Manager": "Doral + Princeton, FL"}},
    "eveliz": {"scorecard_book": ALL_IN_ONE_COLTEN_EVELIZ,
               "scorecard_tab": "Eveliz (B2B) - Ad Scorecard",
               "scorecard_seconds_from_sheet": True, "scorecard": True,
               "scorecard_tag": "U048WU3EUFJ",
               # Valeria 10/14 (scorecard thread, her live ad list): the
               # titles never carry the city, so each ad's city is here.
               "scorecard_cities": {
                   "AT&T Agent- Spanish/English Speaking": "Princeton, FL",
                   # Updated list 10/14 11:40: Assistant moved to Miami
                   # 33157, Customer Account Rep to Hialeah. Closed ads keep
                   # their city for the weeks they ran.
                   "AT&T Assistant": "Miami, FL",
                   "Sales Assistant (AT&T)": "Kendall Lakes, FL",
                   "Entry Level Sales Associate": "Kendall Lakes, FL",
                   "Customer Success Associate": "Kendall, FL",
                   "Entry Level Wireless Associate": "Hialeah Gardens, FL",
                   "Customer Account Representative – Spanish/English": "Hialeah, FL",
                   "Bilingual AT&T Team Member": "Coral Gables, FL",
                   "AT&T Associate (Training Provided)": "Doral, FL",
                   "Customer Solutions Representative": "Miramar, FL",
                   "Sales Representative (AT&T)": "Miami, FL",
                   "AT&T Sales Associate": "Miami, FL",
               }},
    # Colten 10/29: the same Friday post in Jairo's indeed-photos channel,
    # plus the two Fridays before it. No All in One tab (none asked for).
    "jairo": {"scorecard_seconds_from_sheet": True, "scorecard": True,
              "scorecard_tag": "U0BVCKR63CK"},  # Eve 10/29: jairoruizpmg, not U04Q6T14M34
    # Colten 11/19: the same Friday post in Frank's indeed-photos channel.
    # No All in One tab (none asked for).
    "frank": {"scorecard_seconds_from_sheet": True, "scorecard": True,
              "scorecard_tag": "U089GE0HG1H"},  # frankmatos1128 (owner-slack-ids)
}

OFFICES += [
    {
        "key": key, "owner": owner, "tz": _TZ.get(key), "live": key in _LIVE,
        "title_aliases": _ALIASES.get(key, {}),
        "title_only": _TITLE_ONLY.get(key, {}),
        "sheet_id": book, "source_channel": src, "live_channel": live,
        "paused_before": _PAUSED_BEFORE.get(key, ""),
        "rows_from_slack": key in _ROWS_FROM_SLACK,
        "slack_rows_since": _SLACK_ROWS_SINCE.get(key, ""),
        "slack_rows_too": key in _SLACK_ROWS_TOO,
        "slot_replies": key in _SLOT_REPLIES,
        "colon_rows": key in _COLON_ROWS,
        "slots_from_appstream": key in _SLOTS_FROM_APPSTREAM,
        "sources": [{"office_id": oid, "stream": company, "label": company,
                     "tab": tab, "thread_re": re.compile(rx, re.I)}],
        **_SCORECARD_TABS.get(key, {}),
    }
    for key, owner, book, tab, oid, company, src, live, rx in _MORE
]

# Offices that get ONLY the interviewer professional-look check (Camila 12/4:
# "every office in our list"): no Indeed photo threads, no live channel, so
# `live` stays False and every nightly ad-photo pass skips them. Their 1st
# rounds thread in their recruiting room is read the same way (title wording
# seen 12/4). Oren Shezaf is on Camila's list but has no ARS tab and no
# recruiting room we know of -> not here yet.
_APPEARANCE_ONLY = [
    ("blue", "Blue Mendoza", ARS_A_TO_C, "Blue Mendoza", "23773",
     "C0BF3GWFJ73", r"imperial\s*marketing.*1st\s*rounds?"),
    ("ellen", "Ellen Dent", ARS_D_TO_I, "Ellen Dent", "21597",
     "C0BFQSP25T7", r"vanguard\W*management.*1st\s*rounds?"),
    ("jc", "JC Pascual", ARS_J_TO_L, "JC Pascual", "22976",
     "C0AUG01KCN6", r"elevare\s*management.*first\s*rounds?"),
    ("joe_logan", "Joseph Logan", ARS_J_TO_L, "Joseph Logan", "23376",
     "C0AT40DEA3G", r"logan\s*legacy\s*group.*1st\s*rounds?"),
    ("nicolas", "Nicolas Lujan", ARS_M_TO_Q, "Nicolás Luján", "",
     "C0C2W413YJ3", r"summit\s*promotions.*1st\s*rounds?"),
]
OFFICES += [
    {
        "key": key, "owner": owner, "tz": "America/Chicago", "live": False,
        "appearance_only": True,
        "sheet_id": book, "source_channel": src, "live_channel": None,
        "paused_before": "",
        "sources": [{"office_id": oid, "stream": owner, "label": owner,
                     "tab": tab, "thread_re": re.compile(rx, re.I)}],
    }
    for key, owner, book, tab, oid, src, rx in _APPEARANCE_ONLY
]

def office(key: str) -> dict:
    for o in OFFICES:
        if o["key"] == key.strip().lower():
            return o
    raise KeyError(f"no office {key!r} — known: {', '.join(o['key'] for o in OFFICES)}")


def office_zone(o: dict) -> str:
    if o.get("tz"):
        return o["tz"]
    try:
        from automations.first_to_second_below_mark import office_tz
        return office_tz.zone_or_fallback(o["owner"])[0]
    except Exception:                                     # noqa: BLE001
        return "America/Chicago"


TITLE_ALIASES: dict = {}
TITLE_ONLY: dict = {}
ROWS_FROM_SLACK = False     # set by use(); 1st rounds from the Slack thread, not the sheet
SLACK_ROWS_SINCE = ""         # set by use(); "" = THREADS_SINCE
SLACK_ROWS_TOO = False        # set by use(); sheet rows + the "//" lines of the Slack thread
SLOT_REPLIES = False          # set by use(); one reply per time slot, first names (Kash)
COLON_ROWS = False            # set by use(); "Name: notes ... Ad, City Tx" lines (Tre)
SLOTS_FROM_APPSTREAM = False  # set by use(); time+photo replies -> AppStream calendar (Tre)
SLOTS_TRIAL = False           # run.py --slots-from-appstream: _SLOTS_TRIAL_OFFICES too
SECOND_ROUNDS_OWNER = ""      # set by use(); "" = no 2nd-round lines
SCORECARD_SECONDS_FROM_SHEET = False   # set by use()
SCORECARD_TAG = ""            # set by use(); Slack user tagged on the post
SCORECARD_CITIES: dict = {}   # set by use(); {ad title: City cell} for a city-less title
SCORECARD_FUNNEL_OFFICE = ""  # set by use(); AppStream office id -> 2nd (funnel) picture
SCORECARD_FUNNEL_OFFERS = True  # set by use(); False = the sheet's Offered/BOB aren't kept
SCORECARD_REPLACED: dict = {}  # set by use(); {"YYYY-MM-DD" week Monday: [ad titles replaced]}

# The ad scorecard (Raf 10/9): "a weekly scorecard maybe on Friday ... as
# you're testing, posting more frequently so we're going back and forth".
# Posted after the evening ad threads on these weekdays (0 = Monday) in the
# office's photos channel, for offices with "scorecard": True. Raf approved it
# 10/10 ("This looks great") -> Fridays only. Starts on SCORECARD_FROM.
SCORECARD_WEEKDAYS = {4}
SCORECARD_FROM = "2026-10-12"
# The scorecard tab in the office's `scorecard_book` (ours: rewritten whole).
SCORECARD_TAB = "Ad Scorecard"

# One-shot --redo-weekly reloads the 30-minute agent runs AT NIGHT (Eve 12/8):
# a redo is 1-2 h, and while any ad_photo_threads run is alive the wrapper's
# pgrep skips the tick -- a daytime redo would cost EVERY office its 4:30 PM
# post. So they wait for REDO_NIGHT (Central, between the evening posts and
# the 4 AM run), one per tick, each once (state remembers it).
# {office key: first day to reload, "YYYY-MM-DD"}.
SCHEDULED_REDOS = {
    # george:2026-10-26 ran 12/8 and left 11/30 on out (1 of 14 people 12/8):
    # again from 11/30 (a new date is a new tag, so it runs once more).
    "george": "2026-11-30",      # his 1st rounds moved to C0CBZ93BHE0 10/27
    "rafael_f3": "2026-10-26",   # Aldana's 3rd funnel room C0CBEDBFXM2 from 10/26
    # kash:2026-12-07 ran 12/8 (Violeta's "*Name:*" + bare-ad thread read 0
    # people). Again 12/11 night (Eve): Lucia's "Job ad: <...>" lines opened
    # "<...>" threads and shifted ads by one person -- fixed; her 9 "<...>"
    # threads are dropped (--drop-thread). From 12/6 = a new tag (nothing
    # posted 12/6, so it's the same week of 12/7 on).
    "kash": "2026-12-06",
    # jacob:2026-12-01 ran 12/9 but his screenshots come as their own reply
    # since 12/4 (collect.pair_lone_photos): again from 11/30, 6 PM CT 12/10 (Eve).
    "jacob": ("2026-11-30", "2026-12-10 18:00"),
    "algemar": "2026-12-07",     # room moved 12/7 to C0CPJ333UQ7; Lucy read the old one -> 0 people
}
REDO_NIGHT = ((22, 0), (2, 0))   # 10 PM - 2 AM CT: a redo only STARTS in here

# One-shot duplicate-thread merges the 30-minute agent runs on the first tick
# on/after the date (Central) -- off the Mini Control queue and its daily limit.
# {office key: "YYYY-MM-DD"}; each runs once (state remembers it).
SCHEDULED_MERGES = {
    "colten": "2026-09-25",   # Valeria's ad list + Entry Level AM in one thread (Eve 9/24)
    "khalil": "2026-09-26",   # Maddie's ad list; 9/25 run left Retail Bilingual 3 locations, rerun to see why
    "isaiah": "2026-09-25",   # Maddie: city-less Wireless / Event Marketing = the 3-locations ad
    "drew": "2026-09-25",     # Valeria: Team Member / Customer (Service) Rep without a city
    "salik": "2026-09-25",    # Maddie: city-less titles = the one live ad (Dearborn, Sterling Hts, Livonia)
}


def use(o: dict) -> None:
    """Point this module's globals at office `o` for the rest of the pass."""
    global SHEET_ID, SOURCE_CHANNEL_ID, LIVE_CHANNEL_ID, NIGHTLY_PAUSED_BEFORE, SOURCES
    global TITLE_ALIASES, TITLE_ONLY, SECOND_ROUNDS_OWNER, SCORECARD_SECONDS_FROM_SHEET
    global SCORECARD_TAG, SCORECARD_CITIES, SCORECARD_REPLACED, ROWS_FROM_SLACK
    global SCORECARD_FUNNEL_OFFICE, SCORECARD_FUNNEL_OFFERS
    # Raf 11/12 + Eve "aplicalo a todos": every Ad Scorecard gets the funnel
    # picture, read from the office's OWN AppStream office (its source's id).
    SCORECARD_FUNNEL_OFFICE = o.get("scorecard_funnel_office") or (
        next((s["office_id"] for s in o.get("sources") or [] if s.get("office_id")), "")
        if o.get("scorecard") else "")
    SCORECARD_FUNNEL_OFFERS = o.get("scorecard_funnel_offers", True)
    global SLACK_ROWS_SINCE, SLACK_ROWS_TOO, SLOT_REPLIES, COLON_ROWS, SLOTS_FROM_APPSTREAM
    SECOND_ROUNDS_OWNER = o.get("second_rounds_owner") or ""
    SCORECARD_SECONDS_FROM_SHEET = bool(o.get("scorecard_seconds_from_sheet"))
    SCORECARD_TAG = o.get("scorecard_tag") or ""
    SCORECARD_CITIES = o.get("scorecard_cities") or {}
    SCORECARD_REPLACED = o.get("scorecard_replaced") or {}
    TITLE_ALIASES = o.get("title_aliases") or {}
    TITLE_ONLY = o.get("title_only") or {}
    ROWS_FROM_SLACK = bool(o.get("rows_from_slack"))
    SLACK_ROWS_SINCE = o.get("slack_rows_since") or ""
    SLACK_ROWS_TOO = bool(o.get("slack_rows_too"))
    SLOT_REPLIES = bool(o.get("slot_replies"))
    COLON_ROWS = bool(o.get("colon_rows"))
    SLOTS_FROM_APPSTREAM = bool(o.get("slots_from_appstream")) or (
        SLOTS_TRIAL and o.get("key") in _SLOTS_TRIAL_OFFICES)
    SHEET_ID = o["sheet_id"]
    SOURCE_CHANNEL_ID = o["source_channel"]
    LIVE_CHANNEL_ID = o["live_channel"]
    NIGHTLY_PAUSED_BEFORE = o.get("paused_before") or ""
    SOURCES = o["sources"]


# First live test (Eve 2026-09-21): a group DM with Lucy instead of the real
# channel. IDs, not names — Lucy has no users:read.
TEST_DM_USERS = [
    "U045Z8N0ZQC",   # Rafael Hidalgo
    "U07FWSYP3NV",   # Camila Hornos Kraschinsky
    "U04G5HJBGFN",   # Megan Hidalgo
    "U088E2KJEV8",   # Evelyn Sobrino
    "U07R68ZGHT6",   # Perla Falabella
    "U09HN07PPU5",   # Maddie Buck
]

# Found by the header text, never by column letter — the template moves.
COL_DATE = "Date 1st Rd"
COL_NAME = "Full Name"
COL_TITLE = "Ad Title"
COL_INTERVIEWER = "1st Round Interviewer"
COL_QUALIFY = "Qualify"
COL_STARS = "Star Rating"

# How far back the sheet is read to learn which ads are running. Long enough
# that a slow ad still has enough rows to be recognised, short enough that a
# retired ad's old spellings don't compete with today's.
TITLE_LOOKBACK_DAYS = 45
