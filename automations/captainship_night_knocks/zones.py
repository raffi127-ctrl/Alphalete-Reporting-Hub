"""WHICH TIMEZONE EACH CAPTAINSHIP ICD IS IN — the table the night send needs.

Raf, #l10-alphalete 2026-09-07: "Any way that we can get the daily knocking
sheet in an email to the captainships at 9:00pm local time?" He confirmed the
shape the same day: ONE email thread per captain, filled in as each timezone
finishes its day — the Florida office lands at 8 PM Central, Texas replies into
that thread at 9, California at 11. Nobody appears in the email before they
have stopped knocking.

That design has exactly one input the repo did not have: WHERE EACH ICD IS.

WHY THIS IS A TABLE AND NOT A LOOKUP. Ownerville has no per-office timezone.
Its session blob carries `timezoneFullName`, but that describes the LOGGED-IN
ACCOUNT, not the office being viewed — proven 2026-08-25 by impersonating 21
offices, every one of which returned "US/Central" while `officeOwnerName` stayed
"Rafael Hidalgo". The office's own street address IS readable under
impersonation (Company Information, index.cfm?p=767), and that is what
`harvest_zones.py` reads. This file is where the answer is committed.

CONFIRMED vs GUESSED IS THE WHOLE POINT OF THIS MODULE. A wrong zone does not
look like a bug — it looks like an office that got its board an hour early with
two thirds of the day in it, which reads as a bad office rather than a bad
schedule. So an ICD nobody has harvested is NOT quietly filed under Central:
`unconfirmed()` lists it, and `waves()` refuses to place it until it is either
harvested or explicitly pinned here. See `schedule.py` for what the caller does
with that refusal.

THE 11 SEEDED BELOW ARE NOT A SAMPLE, THEY ARE THE ONLY THING ANYONE MEASURED.
They come from `office_metrics.offices.OFFICE_TIMEZONES` (harvested 2026-08-25,
provenance in output/office_addresses.json on Lucy 3) and cover the offices with
their own daily-metrics feed — NOT the ~44 ICDs across the 15 captainships,
which is the roster this report actually mails. Note what they say: four of
eleven are EASTERN and NONE is Pacific. Raf's message assumes a "PST cats"
wave; whether that wave has anybody in it is an open question until the harvest
runs, and `waves()` will simply not emit an empty one.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

# ICD/owner name (as the Org Sales Board roster spells it) -> IANA zone.
# Seeded from OFFICE_TIMEZONES; keyed by OWNER NAME here because the
# captainship rosters identify an ICD by name, not by office_metrics key.
# Extend by running harvest_zones.py, never by guessing from an area code.
ICD_TIMEZONES: Dict[str, str] = {
    "Rashad Reed":      "America/Chicago",               # Lubbock, TX
    "Aya Mohamed":      "America/Indiana/Indianapolis",  # Indianapolis, IN
    "Cyrus Ghaznavi":   "America/Chicago",               # Tyler, TX
    "Hammad Ahmed":     "America/Detroit",               # Southfield, MI
    "Kash Patel":       "America/Chicago",               # Fort Worth, TX
    "Salik Ahmed":      "America/Detroit",               # Southfield, MI
    "Cody Cannon":      "America/Chicago",               # Corpus Christi, TX
    "Haytham Ali":      "America/Chicago",               # Austin, TX
    "Trang Nguyen":     "America/Chicago",               # San Antonio, TX
    "Isaiah Thomas":    "America/Chicago",               # Dallas, TX
    "Nii Armah":        "America/New_York",              # Wilkes-Barre, PA
    # RAF'S CAPTAINSHIP, board spelling (2026-09-14). harvest_zones read these
    # addresses 2026-09-11/12; every city is on addresses.KNOWN_CITIES and the
    # weekend sample went out on them. Several are the SAME office as a line
    # above under its old spelling (Kash Patel = Kash Rai, etc.) — the roster
    # asks by the board's name, so both stay.
    # Raf's own office: the harvest's parser missed it (the master is not
    # impersonated), so it sat out of his own sample. Read by hand off the
    # saved p=767 form 2026-09-14: common_4/5/6 = Irving / TX / 75063.
    "Rafael Hidalgo":   "America/Chicago",               # Irving, TX
    "Aya Al-Khafaji":   "America/Indiana/Indianapolis",  # Indianapolis, IN
    "Cyrus Wade":       "America/Chicago",               # Tyler, TX
    "Haytham Nagi":     "America/Chicago",               # Austin, TX
    "Hasan Salame":     "America/Chicago",               # Waco, TX (2026-11-24)
    "Jacob Dover":      "America/Chicago",               # Memphis, TN
    "Joseph Logan":     "America/Detroit",               # Grandville, MI
    "Kash Rai":         "America/Chicago",               # Fort Worth, TX
    "Muhammad Haque":   "America/Detroit",               # Southfield, MI
    "Nii Tagoe":        "America/New_York",              # PA
    "Omar Mohamad":     "America/Detroit",               # Dearborn, MI (2026-10-27)
    "Salik Mallick":    "America/Detroit",               # Southfield, MI
    "Trang Canavan":    "America/Chicago",               # San Antonio, TX
    # FIBER CAPTAINSHIPS (Eve 2026-09-14: the night mail goes to every fiber
    # captainship). harvest_zones --only <captain> on Lucy 3 the same day.
    # chan
    "Carissa Ng":       "America/New_York",              # Dayton, OH
    "Chan Park":        "America/Chicago",               # Metairie, LA
    "Coel Reif":        "America/Chicago",               # Huntsville, AL
    # Ja Mosley (El Paso, TX) OUT 2026-10-23: office 23882 closed (Eve).
    # Was only in Lucy 3's own auto file; read again on Lucy 5 2026-12-31 so the
    # move there does not drop this office's mail.
    "Jaden Prevost":    "America/Denver",                # Albuquerque, NM
    "Marcial Rodriguez": "America/Chicago",              # Wichita, KS (split state; Wichita is Central)
    "Nicholas Weldon":  "America/Chicago",               # Birmingham, AL
    "Sam Park":         "America/New_York",              # Morrisville, NC
    # starr — the first PACIFIC offices anyone has measured: the 11 PM Central
    # wave is real now.
    "Blue Mendoza":     "America/New_York",              # Charlotte, NC
    # JC Pascual OUT 2026-12-18: office 22976 closed (Eve).
    # Juan Botero Berrio (Concord, CA) OUT 2026-11-05: off Starr's captainship.
    "Miguel Zaragoza":  "America/Los_Angeles",           # 24145; came off Starr's Bay Area team — VERIFY city
    "Milly Villagrana": "America/Los_Angeles",           # Gold River, CA
    "Natalia Gwarda":   "America/Los_Angeles",           # San Leandro, CA
    "Oren Shezaf":      "America/Chicago",               # Kansas City, MO
    "Starr Rodenhurst": "America/Los_Angeles",           # Fremont, CA
    # tony
    "Chris Williams":   "America/Los_Angeles",           # Monterey, CA
    "German Lopez":     "America/Los_Angeles",           # Canoga Park, CA
    # Jay Turnage OUT 2026-11-30: off Tony's captainship (Spectrum).
    "Kobe Cireus":      "America/Chicago",               # Austin, TX
    "Tony Chavez":      "America/Los_Angeles",           # San Diego, CA
    # sahil
    # Andre Burton (Charlotte, NC) OUT 2026-12-09: office 22041 closed (Eve).
    # Brian Tran (Cleveland, OH) OUT 2026-10-29: office 23082 closed (Raf).
    "Marcellus Butler": "America/New_York",              # Raleigh, NC
    "Sahil Multani":    "America/New_York",              # Raleigh, NC
    # jess (3 of 6 — the other three are waiting on Office Access)
    "Jennifer Figueroa": "America/New_York",             # Louisville, KY (split state; Louisville is Eastern)
    "Mercy Ohiokhai":   "America/Los_Angeles",           # Fremont, CA
    "Sebastian Gutierrez": "America/Los_Angeles",        # Fresno, CA
    # pat (the rest of his roster is not reachable in ownerville yet)
    "Eric Zech":        "America/Chicago",               # San Antonio, TX
    "Francisco Castillo": "America/Chicago",             # Houston, TX
    "Gabe Perez":       "America/Los_Angeles",           # Fremont, CA
    "Hasani Lynch":     "America/Chicago",               # Austin, TX
    "John Richard Young": "America/Los_Angeles",         # Canoga Park, CA
    "Stergios Kasapidis": "America/New_York",            # Sandy Springs, GA
    "Tre Mitchell":     "America/Chicago",               # TX (harvest: Central)
    # wayne (2 of 6 — Wayne Rude, Andrew Burris, Steven Sykes, Alex Turzynski
    # are waiting on Office Access)
    "Christian Esposito": "America/New_York",            # Orlando, FL (split state; Orlando is Eastern)
    "Michael Murphy":   "America/New_York",              # Atlanta, GA
    "Elijah Armstrong": "America/Chicago",               # Little Rock, AR (back in 2026-12-21)
    # raf (EXTRA_KNOCK_OWNERS, not on his board block). Ownerville access
    # granted 2026-09-14 evening; placed that night WITHOUT the address harvest
    # (Lucy 3's session was busy with the waves): 1,000+ of her Order Log sales
    # are ZIP 933xx Bakersfield / 93277 Visalia, all California = one zone.
    # harvest_zones --icd "Nuri Burgos" re-checks the office address at 00:05 CT.
    "Nuri Burgos":      "America/Los_Angeles",           # Bakersfield, CA (Order Log ZIPs)
    # NDS CAPTAINSHIPS (Eve 2026-09-15 evening: the 9 PM mail goes to NDS too).
    # harvest_zones --only khalil / colten / jairo on Lucy 3 the same evening.
    # Only offices with Office Access can be read; the rest join the day their
    # access is granted and their line is added here.
    # khalil
    "Isaiah Revelle":   "America/Chicago",               # Dallas, TX
    "Khalil Mansour":   "America/Chicago",               # Dallas, TX
    "Maxamad Aden":     "America/Chicago",               # San Antonio, TX
    # The harvest held McAllen back ("TX is split … not a confirmed city").
    # Checked by hand: McAllen is Hidalgo County, deep South Texas — Central;
    # only El Paso and Hudspeth counties are Mountain.
    "Juan Lucio":       "America/Chicago",               # McAllen, TX
    # colten. Doral is Miami-Dade — the peninsula, so Eastern; the harvest
    # holds Florida back on purpose because the western panhandle is Central.
    "Colten Wright":    "America/New_York",              # Doral, FL
    "Jose Velasquez":   "America/Los_Angeles",           # Sacramento, CA
    "Taylor Nickerson": "America/New_York",              # Henrico, VA
    # Nicholas Weldon 2026-11-25: "Justin Clowdus in Louisville Ky". Louisville
    # is Eastern (same check as Jennifer Figueroa); not harvested.
    "Justin Clowdus":   "America/New_York",              # Louisville, KY
    # jairo — the rest of his roster is waiting on Office Access. Maitland is
    # Orange County, next to Orlando: peninsula, Eastern (same check as Doral).
    "Drew Tepper":      "America/New_York",              # Maitland, FL
    # solo (run.SOLO_OFFICES, no captainship). Office Access granted
    # 2026-10-24. The office address on ownerville is Philadelphia, but his
    # team knocks on the West Coast: his reply to the first mail (Sat 10/24)
    # was "Its only 356 PST my guys will knock a lot longer". The wave follows
    # where the doors are, not the office address.
    "Aaron Nimako":     "America/Los_Angeles",           # team knocks Pacific
    # Rafael 2026-11-04, mail "Knocking report". Alex is solo (run.SOLO_OFFICES);
    # his harvest failed 11/5, so his market comes from Nelros's "RES ATT
    # Participants October 12-16". Austin is on Pat's roster; harvest 11/5 = Pacific.
    "Alex Roberts":     "America/Los_Angeles",           # Portland, OR
    "Austin Eldredge":  "America/Los_Angeles",           # Anaheim, CA
    # harvest_zones (all captainships) on Lucy 3, 2026-12-16 — the 12/15 notice
    # left 31 offices out of every wave: the harvest only ran on its own once
    # (run.harvest_landed), so offices added to a captainship later were never
    # read. Only offices whose owner already has an address in owners.py go in;
    # read by the harvest, or a split-state city checked by hand (FL: only the
    # western panhandle is Central).
    "Zaid Arabiyat":    "America/New_York",              # Woburn, MA
    "Karrington Moody": "America/Los_Angeles",           # Orange, CA (DROP_KNOCK_OWNERS for now)
    "George Delgado":   "America/New_York",              # Fort Myers, FL
    "Joseph Delgado":   "America/New_York",              # Fort Myers, FL
    "Jairo Ruiz":       "America/New_York",              # Doral, FL
    # Same harvest; owner email approved by Eve 2026-12-16.
    "Atef Choudhury":   "America/Denver",                # Denver, CO
    "Ozzy Centeno":     "America/Chicago",               # Milwaukee, WI
    "Vincent Dodson":   "America/Chicago",               # Lubbock, TX
    "Carlos Hidalgo":   "America/Chicago",               # Grand Prairie, TX
    "Ryan Mcspadden":   "America/Chicago",               # Plano, TX
    "Sheree Rodriguez": "America/Chicago",               # Midland, TX
    "Jess Lieberman":   "America/New_York",              # Boca Raton, FL
    # Muhammad Haque: the harvest read Houston, TX; Eve 2026-12-16 "haque es
    # michigan" — the Southfield line above stands.
}

# What a wave is CALLED in the email subject and in the log. Keyed by zone so a
# new zone must be spelled here rather than posting a name nobody recognises —
# the same rule knocks_intraday.ZONE_ABBR follows for its captions.
ZONE_LABEL: Dict[str, str] = {
    "America/New_York":              "Eastern",
    "America/Detroit":               "Eastern",
    "America/Indiana/Indianapolis":  "Eastern",
    "America/Chicago":               "Central",
    "America/Denver":                "Mountain",
    "America/Phoenix":               "Mountain",
    "America/Los_Angeles":           "Pacific",
}

# Standard-time spelling year-round, on purpose: Megan 2026-08-25 ("CST instead
# of central") — nobody here writes CDT in August.
ZONE_ABBR: Dict[str, str] = {
    "America/New_York":              "EST",
    "America/Detroit":               "EST",
    "America/Indiana/Indianapolis":  "EST",
    "America/Chicago":               "CST",
    "America/Denver":                "MST",
    "America/Phoenix":               "MST",
    "America/Los_Angeles":           "PST",
}

# Waves go out east to west, because that is the order the days actually end.
# Sorting by the zone's offset would be the same thing said less clearly, and
# would also silently re-order twice a year when DST splits Phoenix from Denver.
_WAVE_ORDER = ("Eastern", "Central", "Mountain", "Pacific")


def normalize(name: str) -> str:
    return " ".join((name or "").strip().split()).lower()


_BY_NORM = {normalize(k): v for k, v in ICD_TIMEZONES.items()}

# ---------------------------------------------------------------------------
# THE HARVESTED LAYER — off by default, and that default is the whole point.
#
# The table above is the record of what a PERSON checked. `harvest_zones.py`
# can read ~44 addresses in one unattended pass, but a scraper writing straight
# into that table would erase the distinction between "we know" and "a page
# rendered plausibly at 10 PM on a Friday". So the harvest lands in a JSON file
# and a caller must ASK for it: `enable_harvested()`.
#
# Eve asked for the first sample send to run unattended over the weekend
# (2026-09-11), which is exactly the case that needs this: the addresses land at
# ~10:45 PM Friday and nobody is at a keyboard until Monday. What makes that
# safe is not the zones being better — it is WHO THE MAIL GOES TO. The sample
# goes to Raf and Eve and to nobody else (mail.SAMPLE_RECIPIENTS), so a zone
# harvested wrong costs the two of them a board at the wrong hour and costs an
# ICD nothing. A LIVE send must never enable this layer; `run.py --live`
# refuses to.
#
# `provenance()` is how the email says which is which — every harvested ICD is
# named in the mail's footer, so the person reading it knows what still needs a
# human's eye on Monday.
# ---------------------------------------------------------------------------

HARVESTED_JSON = Path("output") / "icd_zones_harvested.json"

_HARVESTED: Dict[str, str] = {}
_HARVESTED_PATH: Optional[str] = None


def enable_harvested(path=None) -> int:
    """Load the harvested zones as a SECOND lookup layer. Returns how many.

    The confirmed table always wins: this only ever answers for an ICD the
    table has no line for. Missing or unreadable file = zero loaded, which
    leaves the module exactly as it was — an unattended run that cannot find
    the harvest must behave like one that was never harvested (those ICDs stay
    out of every wave), never like one that guessed.
    """
    global _HARVESTED, _HARVESTED_PATH
    p = Path(path) if path else HARVESTED_JSON
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — no harvest is a state, not a crash
        _HARVESTED, _HARVESTED_PATH = {}, None
        return 0
    loaded = {}
    for icd, zone in (raw.get("zones") or {}).items():
        if zone in ZONE_LABEL and normalize(icd) not in _BY_NORM:
            loaded[normalize(icd)] = zone
    _HARVESTED, _HARVESTED_PATH = loaded, str(p)
    return len(loaded)


def harvested_source() -> Optional[str]:
    """Which file the harvested layer came from, or None if it is off."""
    return _HARVESTED_PATH


def provenance(icd: str) -> Optional[str]:
    """'confirmed' (a person checked it), 'harvested' (a scrape did), or None."""
    n = normalize(icd)
    if n in _BY_NORM:
        return "confirmed"
    if n in _HARVESTED:
        return "harvested"
    return None


# ---------------------------------------------------------------------------
# THE AUTO LAYER — the one exception to "a scraper never writes a live zone".
#
# Eve 2026-09-24, on Shealey Miller (office 23858, access not granted yet):
# "pido acceso en ownerville y cuando lo tengamos sumala automaticamente".
# Nobody can read the office address before the grant, and nobody will be at a
# keyboard when it lands. So an ICD listed in AUTO_ZONE_ICDS — and ONLY those —
# may take the zone `await_zone.py` harvests once access works. It lands in
# AUTO_ZONE_JSON, is used in LIVE too, and Eve gets a mail naming the city so a
# wrong read is one look away. The confirmed table still wins, and every other
# ICD keeps the old rule.
# ---------------------------------------------------------------------------

# Eve 2026-12-02: Jaden Prevost (office 24313, Chan's captainship, knocks
# only) — access to 24313 landed; same rule, the next await_zone run places him.
AUTO_ZONE_ICDS: Tuple[str, ...] = ("Shealey Miller", "Jaden Prevost")

AUTO_ZONE_JSON = Path("output") / "icd_zones_auto.json"

_AUTO_NORM = {normalize(n) for n in AUTO_ZONE_ICDS}


def load_auto(path=None) -> Dict[str, str]:
    """{normalized icd: zone} from the auto file, limited to AUTO_ZONE_ICDS.
    Missing or unreadable file = {} (those ICDs stay out, as before)."""
    p = Path(path) if path else AUTO_ZONE_JSON
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — no file is a state, not a crash
        return {}
    out = {}
    for icd, rec in (raw.get("zones") or {}).items():
        zone = rec.get("zone") if isinstance(rec, dict) else rec
        n = normalize(icd)
        if n in _AUTO_NORM and zone in ZONE_LABEL:
            out[n] = zone
    return out


def zone_for(icd: str) -> Optional[str]:
    """The ICD's IANA zone, or None if nobody has harvested it.

    None is a real answer and callers must handle it. Defaulting an unknown
    office to Central would put it in the 9 PM wave, which is right for most of
    Texas and an hour early for Michigan — and an hour early means the board
    goes out with the last hour of knocking missing, which is indistinguishable
    from a slow night.
    """
    n = normalize(icd)
    hit = _BY_NORM.get(n) or _HARVESTED.get(n)
    if hit or n not in _AUTO_NORM:
        return hit
    return load_auto().get(n)


def label_for(icd: str) -> Optional[str]:
    z = zone_for(icd)
    return ZONE_LABEL.get(z) if z else None


def abbr_for(icd: str) -> Optional[str]:
    z = zone_for(icd)
    return ZONE_ABBR.get(z) if z else None


def unconfirmed(icds: Iterable[str]) -> List[str]:
    """The ICDs in `icds` this table cannot place, in the order given.

    Printed by every caller before it sends anything. An ICD on this list is
    not in tonight's email at all — see `waves()`.
    """
    return [i for i in icds if zone_for(i) is None]


def waves(icds: Iterable[str]) -> List[Tuple[str, List[str]]]:
    """[(wave label, [icd, …]), …] east to west, skipping empty waves.

    Empty waves are dropped rather than sent blank: if no ICD in a captainship
    is Pacific, that captain gets no 11 PM reply, and the thread simply ends at
    its last real wave. Raf's message names a PST wave; none of the eleven
    offices anyone has measured is Pacific, so that wave may well never fire.
    An empty email at 11 PM saying nothing happened would be worse than silence.

    ICDs with no known zone are OMITTED. They are the caller's to report — see
    `unconfirmed()`. Dropping them is deliberate: a board is a claim about a
    finished day, and we cannot make that claim for an office whose clock we do
    not know.
    """
    by_label: Dict[str, List[str]] = {}
    for icd in icds:
        lab = label_for(icd)
        if lab is None:
            continue
        by_label.setdefault(lab, []).append(icd)
    return [(lab, by_label[lab]) for lab in _WAVE_ORDER if by_label.get(lab)]
