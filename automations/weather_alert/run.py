"""Daily 6am weather forecast for the DFW team → #alphalete-sales.

Pulls today's forecast from Open-Meteo (free, NO API key) and posts a plain,
matter-of-fact forecast — temp, precipitation, what to wear, what to bring —
to #alphalete-sales. Runs unattended on the always-on Mac mini at 6am Central.

    python -m automations.weather_alert.run            # post to Slack
    python -m automations.weather_alert.run --dry-run  # print only, no post

Deps already in the venv: requests (Open-Meteo), slack_sdk (posting, via
automations.shared.slack_metrics_post). Needs on the machine: the Slack user
token (~/.config/recruiting-report/slack-user-token) to post.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

import requests

# DFW metro (coordinates: Frisco, TX)
LAT, LON = 33.1507, -96.8236
LOCATION = "DFW"
TZ = "America/Chicago"

# WMO weather codes → plain description (Open-Meteo's daily weather_code).
_WMO = {
    0: "clear and sunny", 1: "mostly sunny", 2: "partly cloudy", 3: "cloudy",
    45: "foggy", 48: "foggy", 51: "drizzly", 53: "drizzly", 55: "drizzly",
    61: "rainy", 63: "rainy", 65: "heavy rain", 66: "freezing rain",
    67: "freezing rain", 71: "snowy", 73: "snowy", 75: "heavy snow",
    77: "snow grains", 80: "rain showers", 81: "rain showers",
    82: "heavy showers", 85: "snow showers", 86: "snow showers",
    95: "thunderstorms", 96: "thunderstorms with hail", 99: "severe thunderstorms",
}


# Open-Meteo is free/best-effort and occasionally throws a transient 503 or
# connection blip (2026-07-05: one 503 killed the whole 6am post). Retry a few
# times with backoff so a single upstream hiccup never eats the daily forecast.
_FETCH_RETRIES = 4
_FETCH_BACKOFF = (2, 5, 10)  # seconds between attempts 1→2, 2→3, 3→4


# EVERY ECO OFFICE GETS ITS OWN, in its own city, in the channel its
# SaraPlus alerts already land in (Megan 2026-09-25: "roll it out to all
# offices"). Cities were read off the zip codes in each office's knocks
# relay; DFW is fetched ONCE and shared by every DFW office (one pull, many
# channels). Add an office here when it enrolls; an office not listed, or
# with no approved alert channel, is skipped and named in the log.
CITIES = {
    "dfw": ("DFW", 33.1507, -96.8236, "America/Chicago"),
    "houston": ("Houston, TX", 29.7604, -95.3698, "America/Chicago"),
    "indianapolis": ("Indianapolis, IN", 39.7684, -86.1581, "America/New_York"),
    "miami": ("Hollywood / Miami, FL", 26.0112, -80.1495, "America/New_York"),
    # drew / Precision Management: 800 Trafalgar Ct, Maitland FL 32751 (their
    # site's contact page, 2026-09-28) -- the Orlando area.
    "orlando": ("Maitland / Orlando, FL", 28.6275, -81.3631, "America/New_York"),
    # aiden / Atoori Management: Megan 2026-11-03 "Aiden is in LA".
    "los_angeles": ("Los Angeles, CA", 34.0522, -118.2437, "America/Los_Angeles"),
    # nigel / VP Executives: 97211-97232 (NE Portland) + 97302 (Salem) in his
    # AT&T order log, 2026-11-06; his 2nd office's 850xx Phoenix zips are a minority.
    "portland": ("Portland, OR", 45.5152, -122.6784, "America/Los_Angeles"),
    "phoenix": ("Phoenix, AZ", 33.4484, -112.0740, "America/Phoenix"),
    "kansas_city": ("Kansas City, MO", 39.0997, -94.5786, "America/Chicago"),
    # maxamad / Maximal Management: San Antonio per his OwnerVille office
    # address (harvest_zones, 2026-09-28).
    "san_antonio": ("San Antonio, TX", 29.4241, -98.4936, "America/Chicago"),
    # Metrics-only offices (below): cities from the person-checked comments in
    # captainship_night_knocks/zones.py.
    "lubbock": ("Lubbock, TX", 33.5779, -101.8552, "America/Chicago"),
    "southfield": ("Southfield / Detroit, MI", 42.4734, -83.2219, "America/Detroit"),
    "corpus_christi": ("Corpus Christi, TX", 27.8006, -97.3964, "America/Chicago"),
    "austin": ("Austin, TX", 30.2672, -97.7431, "America/Chicago"),
    "waco": ("Waco, TX", 31.5493, -97.1467, "America/Chicago"),
    "denver": ("Denver, CO", 39.7392, -104.9903, "America/Denver"),
    "abilene": ("Abilene, TX", 32.4487, -99.7331, "America/Chicago"),
    # sahil / M Coast: Raleigh NC (captainship_night_knocks.zones), 2026-11-04.
    "raleigh": ("Raleigh, NC", 35.7796, -78.6382, "America/New_York"),
    # starr / Nova Management: Fremont CA (captainship_night_knocks.zones), 2026-11-04.
    "fremont": ("Fremont, CA", 37.5485, -121.9886, "America/Los_Angeles"),
    "san_leandro": ("San Leandro, CA", 37.7249, -122.1561, "America/Los_Angeles"),
    "grandville": ("Grandville / Grand Rapids, MI", 42.9095, -85.7631, "America/Detroit"),
    "wilkes_barre": ("Wilkes-Barre, PA", 41.2459, -75.8813, "America/New_York"),
    "memphis": ("Memphis, TN", 35.1495, -90.0490, "America/Chicago"),
    # jamis / Midspire: "Chicago Business Development Consulting" is the
    # company's own site title (midspireinc.com, 2026-10-06).
    "chicago": ("Chicago, IL", 41.8781, -87.6298, "America/Chicago"),
    # jenny / Figspire Management: Louisville, KY (Megan, 2026-10-06).
    "louisville": ("Louisville, KY", 38.2527, -85.7585, "America/New_York"),
    # luke / Takeoff Enterprises: Santa Clara, CA -- the company's own site
    # (takeoffenterprise.com) and its CA filing, 2026-10-06. OwnerVille could
    # not find him under Raf's login (not on the Office Access list).
    "santa_clara": ("Santa Clara, CA", 37.3541, -121.9552, "America/Los_Angeles"),
    "sacramento": ("Sacramento, CA", 38.5816, -121.4944, "America/Los_Angeles"),
    "mcallen": ("McAllen, TX", 26.2034, -98.2300, "America/Chicago"),
    "boston": ("Boston, MA", 42.3601, -71.0589, "America/New_York"),
    # valeria / Altura Marketing: Tampa, FL -- the company's own site
    # (alturamarketinginc.com, 410 S Ware Blvd), 2026-10-08.
    "tampa": ("Tampa, FL", 27.9506, -82.4572, "America/New_York"),
    # darius / First Jump Management: West Allis, WI office, Milwaukee leads
    # (Tableau lead-penetration crosstab), 2026-12-23.
    "milwaukee": ("Milwaukee, WI", 43.0389, -87.9065, "America/Chicago"),
    "deerfield_beach": ("Deerfield Beach, FL", 26.3184, -80.0998, "America/New_York"),
    # joseph-delgado / Golden View Solutions: Fort Myers / Cape Coral -- 13 of
    # his 20 NDS sale zips in Tableau's lead-penetration crosstab are 339xx,
    # the rest Sarasota / North Port (342xx), 2026-10-29.
    "fort_myers": ("Fort Myers, FL", 26.6406, -81.8723, "America/New_York"),
}
OFFICE_CITY = {
    "kash": "dfw", "cyrus": "dfw", "carlos": "dfw", "carlos-b2batt": "dfw",
    "ryan": "dfw", "khalil": "dfw", "khalil-nds": "dfw",
    "roshan": "houston", "aya": "indianapolis", "colten": "miami",
    # Eveliz Wright: same South Shore company as colten -- B2B room
    # #south-shore-b2b-sales (2026-10-05). eveliz-b2batt is a duplicate
    # sign-up of the same form; only `eveliz` relays, so only it is listed.
    "eveliz": "miami",
    "isaiah": "dfw",            # Legacy office, Dallas (office_metrics has him Central)
    "drew": "orlando",          # back 2026-09-28; #precision-management-att-sales
    # ONE key only, on purpose: he enrolled twice (maxamad + maxamad-nds) into
    # the same #maximal-sales, and both are approved. Listing both would post
    # the forecast twice into one room. Re-key if his machine relays as -nds.
    "maxamad": "san_antonio",
    # Jamis Garay / Midspire, Chicago -- #jamis-sales (Megan 2026-10-06: "Jamis
    # is missing weather report"). ONE key only: he runs Box (jamis10) and
    # AT&T (jamis) on one Mac into the same room; listing both would post the
    # forecast twice. His B2B metrics + trackers moved into this same room on
    # 2026-10-06 (Megan); b2b_metrics is not in the metrics fan-out below, so
    # the room still gets exactly one forecast.
    "jamis": "chicago",
    # Jennifer Figueroa / Figspire, Louisville -- #figspire (2026-10-06). ONE
    # key: her form minted jennifer + jennifer-att into the same room.
    "jennifer": "louisville",
    # Luke Baldwin / Takeoff Enterprises, Santa Clara -- #takeoff-b2b
    # (2026-10-06). ONE key: his form minted luke + luke-b2batt + luke2 into
    # the same room; his metrics office (also `luke`) posts to that room too,
    # and the per-room de-dupe below keeps it to one forecast.
    "luke": "santa_clara",
    # Valeria Tristan / Altura Marketing, Tampa (2026-10-08). Her ECO key;
    # her metrics office is B2B, which the metrics fan-out does not cover.
    "valeria": "tampa",
}

# B2B METRICS OFFICES NOT ON LUCY ECO (Megan 2026-12-23, Darius). The ECO list
# above needs an approved alert room and the metrics map below reads only
# office_metrics, so a B2B office without its own computer is in neither. Room
# comes from b2b_metrics.offices. When he enrolls in ECO, move his key up to
# OFFICE_CITY (one forecast per room either way).
B2B_CITY = {
    "darius": "milwaukee",      # First Jump Management, West Allis WI; Central
}

# EVERY METRICS CHANNEL GETS IT TOO (Megan 2026-09-29: "all metrics channels
# should also be getting the lucy weather post"). Channels come from
# office_metrics.offices, so a new metrics office is covered the day it is
# added -- as long as it has a city: OFFICE_CITY above, else this map.
# test_offices fails for a metrics office with neither. Email-only offices
# (Joseph, Christian) have no channel and are skipped.
METRICS_CITY = {
    "atef": "denver",
    "rashad": "san_antonio", "hammad": "southfield", "salik": "southfield",
    "cody": "corpus_christi", "haytham": "austin", "trang": "san_antonio",
    "nii": "wilkes_barre", "jacob": "memphis",
    "jairo": "miami",           # Profits Management, Miami (305)
    "frank": "deerfield_beach", # Peak Management, Deerfield Beach FL (Megan 2026-10-09); ECO key frank
    "hasani": "austin",         # Covenant United, Austin TX (OwnerVille office address, harvested 2026-10-20)
    "steve": "abilene",         # Luxe Global Consulting, Abilene TX -- #luxe-chat (2026-10-21); Central
    "jose": "sacramento",       # Legacy Shore Marketing, Sacramento CA (Megan 2026-10-28); Pacific; #westwavesales
    "aiden": "los_angeles",     # Atoori Management (NDS), Los Angeles (Megan 2026-11-03); Pacific; #odysseyy
    "george-delgado": "miami",  # Skyline Elite (NDS), Miami office (Colten 2026-11-12); Eastern; channel from ECO sign-up
    "nigel": "phoenix",         # VP Executives (ATT Fiber): Phoenix now, Los Angeles from 2026-11-30 (Megan 2026-11-06, CITY_CHANGES); #vp-sales
    "oren": "kansas_city",      # Omnia Management (ATT Fiber 22536): order-log zips 66062/66212/641xx = KC metro (2026-11-06); Central; channel from ECO sign-up
    "miguel": "sacramento",     # Nobilis Marketing Group (ATT Fiber 24145): order-log zips 95841/95826/95827 + Marysville/Yuba City (2026-11-06); Pacific; channel from ECO sign-up
    "emiliano": "sacramento",   # Vincere Marketing (ATT Fiber 22001), Emiliano "Milly" Villagrana: Gold River CA = Sacramento (captainship zones.py); Pacific; channel from ECO sign-up
    "natalia": "san_leandro",   # Zora Industries (ATT Fiber 23431), Natalia Gwarda: San Leandro CA (captainship zones.py); Pacific; channel from ECO sign-up
    "hasan": "waco",            # Ascend Elite Marketing (ATT Fiber 24337), Hasan Salame: Waco TX (captainship zones.py); Central; channel from ECO sign-up
    "vincent": "lubbock",       # Relevant Specialized Connections (ATT Fiber 24332), Vincent Dodson: Lubbock TX (ad_photo_threads config); Central; #rsc-sales
    "jean": "kansas_city",      # Good Strategies, Inc. (ATT Fiber 24459), Jean Bueno: Kansas City MO (OwnerVille office address, read 2027-01-01); Central; #goodstrategies
    "dana": "houston",          # Third Coast Events (NDS), Dana Iverson: Houston TX (OwnerVille office address, harvested 2026-12-10); Central; #thirdcoast-sales
    "juan": "corpus_christi",   # Juan Lucio / Lucio Marketing (NDS): customer zips 784xx Corpus Christi (NDS order log 2026-11-09; OV address says McAllen); Central; #juan-lucio-metrics
    "zaid": "boston",           # Zaid Arabiyat / Aces Acquisitions (NDS): zips 02124 Boston, 03103 Manchester NH, 03060 Nashua, 01841 Lawrence (NDS order log 2026-11-09); EASTERN; #zaid-arabiyat-metrics
    "sahil": "raleigh",         # M Coast, Raleigh NC; Eastern; channel from ECO sign-up
    "starr": "fremont",         # Nova Management, Fremont CA; Pacific; channel from ECO sign-up
    "omar": "southfield",       # Kalkan Marketing, Dearborn MI (next door to Detroit); Eastern
    "atef": "denver",           # Domin8 Acquisitions, Denver CO (reps: "whole denver office"); Mountain
    "samuel": "orlando",        # Dynasty Growth Group: 590 of 846 NDS orders (8/31-10/4) installed in Kissimmee/Orlando; OV access to 23751 pending for the street address
    "joseph": "grandville",     # Logan Legacy Group, Grandville MI (OwnerVille office address, harvested 2026-10-20); #logan-legacy-sales
    "jenny": "louisville",      # Figspire Management (metrics key; ECO key is jennifer)
    "tre": "houston",           # Mission III Management, Houston -- #mission-iii-sales (2026-10-07)
    "joseph-delgado": "fort_myers",  # Golden View Solutions (NDS), sales in Fort Myers/Cape Coral per Tableau zips; #goldenview-d2d-sales. NOT "joseph" (= Logan)
}


def _fetch_forecast(lat: float = LAT, lon: float = LON, tz: str = TZ) -> dict:
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}"
        "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
        "wind_speed_10m_max,weather_code"
        "&hourly=precipitation_probability,temperature_2m"
        "&temperature_unit=fahrenheit&wind_speed_unit=mph&precipitation_unit=inch"
        f"&timezone={tz}&forecast_days=1"
    )
    last_err: Exception | None = None
    for attempt in range(_FETCH_RETRIES):
        try:
            resp = requests.get(url, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as e:
            last_err = e
            if attempt < _FETCH_RETRIES - 1:
                wait = _FETCH_BACKOFF[attempt]
                print(f"[weather] fetch attempt {attempt + 1} failed "
                      f"({type(e).__name__}: {e}); retrying in {wait}s", flush=True)
                time.sleep(wait)
    raise last_err  # exhausted retries — surface the last error to main()


def _fmt_hour(h: int) -> str:
    """24h int → '3pm' / '12pm' / '7am'."""
    suffix = "am" if h < 12 else "pm"
    h12 = h % 12 or 12
    return f"{h12}{suffix}"


def _summarize(fc: dict) -> dict:
    daily = fc["daily"]
    hourly = fc.get("hourly", {})
    hi = round(daily["temperature_2m_max"][0])
    lo = round(daily["temperature_2m_min"][0])
    wind = round(daily["wind_speed_10m_max"][0])
    rain_prob = int(daily["precipitation_probability_max"][0] or 0)
    code = daily["weather_code"][0]
    conditions = _WMO.get(code, "mixed conditions")

    # Peak rain window (only call it out if it's a real chance).
    rain_time = None
    probs = hourly.get("precipitation_probability") or []
    times = hourly.get("time") or []
    if probs and times:
        peak_i = max(range(len(probs)), key=lambda i: probs[i] or 0)
        if (probs[peak_i] or 0) >= 30:
            try:
                rain_time = _fmt_hour(int(times[peak_i][11:13]))
            except Exception:
                rain_time = None
    return {
        "hi": hi, "lo": lo, "wind": wind, "rain_prob": rain_prob,
        "rain_time": rain_time, "conditions": conditions,
    }


# ---- Plain, matter-of-fact forecast (Megan 2026-06-24: dropped the Lucy hype) ----
# Layout, fully Python-built (no AI, no greeting/sign-off):
#   Today's Weather Forecast
#   Temp: high <hi>°F / low <lo>°F
#   Precipitation: <chance + time + type, or "none expected">
#   Recommended dressing: <weather-driven>
#   Recommended to bring: <water / sunscreen / umbrella / bug spray>

_WET_WORDS = ("storm", "thunder", "rain", "shower", "drizzle", "snow", "sleet")


def _precip_type(s: dict) -> str:
    """The precip word from the forecast conditions, if any (else '')."""
    c = (s.get("conditions") or "").strip().lower()
    return c if any(w in c for w in _WET_WORDS) else ""


def _is_wet(s: dict) -> bool:
    """Bring-rain-gear trigger: a real (>=30%) chance of precip. The condition
    code can read 'thunderstorms' at a 2% chance — we don't push rain gear for
    that; it shows as 'isolated' in the precipitation line instead."""
    return s["rain_prob"] >= 30


def _precipitation(s: dict) -> str:
    kind = _precip_type(s)
    when = f" around {s['rain_time']}" if s.get("rain_time") else ""
    if s["rain_prob"] >= 30:
        return f"{s['rain_prob']}% chance{when}, {kind or 'rain'}"
    if kind:
        return f"{s['rain_prob']}% chance (isolated {kind})"
    return "none expected"


def _recommended_dressing(s: dict) -> str:
    if s["hi"] >= 85:
        base = "light field clothes, hat & sunscreen"
    elif s["hi"] <= 45:
        base = "warm layers"
    else:
        base = "standard field clothes"
    if _is_wet(s):
        base += "; rain jacket / outer layer"
    return base


def _recommended_bring(s: dict) -> str:
    items = ["water"]
    if not _is_wet(s) and s["hi"] >= 75:
        items.append("sunscreen")
    if _is_wet(s):
        items.append("umbrella")
    if s["hi"] >= 75:
        items.append("bug spray")
    return ", ".join(items)


def _condition_emoji(s: dict) -> str:
    """Header icon reflecting the actual sky."""
    c = (s.get("conditions") or "").lower()
    if "thunder" in c:
        return "⛈️"
    if "freezing" in c:
        return "🧊"
    if "snow" in c or "sleet" in c:
        return "❄️"
    if "rain" in c or "shower" in c or "drizzl" in c:
        return "🌧️"
    if "fog" in c:
        return "🌫️"
    if "partly" in c:
        return "⛅"
    if "cloud" in c:
        return "☁️"
    if "sunny" in c or "clear" in c:
        return "☀️"
    return "🌤️"


def _build_message(s: dict, city: str = LOCATION) -> str:
    """The plain daily forecast — no greeting, hype, nicknames, or sign-off.
    The city is in the header (Megan 2026-09-25) now that ten rooms get one."""
    return "\n".join([
        f"{_condition_emoji(s)} Today's Weather Forecast — {city}",
        f"🌡️ Temp: high {s['hi']}°F / low {s['lo']}°F",
        f"🌧️ Precipitation: {_precipitation(s)}",
        f"👕 Recommended dressing: {_recommended_dressing(s)}",
        f"🎒 Recommended to bring: {_recommended_bring(s)}",
    ])


def office_posts() -> list:
    """[(office_key, city_key, [channel_id, ...])] for every ECO office that
    has a city here AND an approved alert channel. Read-only."""
    from automations.icd_alerts import post as P
    approved = P.approved_channels()
    out = []
    for key, city in OFFICE_CITY.items():
        chans = [c.id for c in (approved.get(key) or [])]
        if chans:
            out.append((key, city, chans))
    return out + metrics_posts() + b2b_posts()


def b2b_posts() -> list:
    """The same rows for B2B_CITY's offices. One still held to a person (no
    room yet) is skipped and starts by itself once its row has the channel."""
    from automations.b2b_metrics import offices as B
    out = []
    for key, city in B2B_CITY.items():
        o = B.OFFICES.get(key)
        if o and str(o.channel_id).startswith("C"):
            out.append((key, city, [o.channel_id]))
        else:
            print(f"[weather] {key}: no channel yet -- skipped", flush=True)
    return out


def metrics_posts() -> list:
    """[(office_key, city_key, [channel_id], token_file)] for every Slack
    metrics office. token_file is set only for a channel in another workspace
    (trang -> FRESH SUCCESS); empty means the machine's own Lucy token."""
    from automations.office_metrics import offices as O
    out = []
    for key, o in O.OFFICES.items():
        if not o.channel_id:
            continue                      # email-only office
        if not str(o.channel_id).startswith("C"):
            # HELD TO A PERSON, NOT A ROOM. A new office whose ECO sign-up has
            # not named its channel yet parks on Megan's DM (jenny, luke,
            # 2026-10-06); a daily forecast to her DM is noise, and a test
            # that demands a city for it is asking for a city nobody knows yet.
            print(f"[weather] {key}: destination is a DM hold, not a channel -- skipped", flush=True)
            continue
        city = _city_today(key, OFFICE_CITY.get(key) or METRICS_CITY.get(key))
        if not city:
            print(f"[weather] {key}: metrics office with no city -- skipped", flush=True)
            continue
        out.append((key, city, [o.channel_id], o.slack_token_file))
    return out


# AN OFFICE THAT IS MOVING: the forecast switches city on a date, by itself.
# key -> (first day in the new city, ISO date; new CITIES key). Megan 2026-11-06
# on Nigel Marshall: "on the last of the month his weather should change from
# Phoenix to LA."
CITY_CHANGES = {
    "nigel": ("2026-11-30", "los_angeles"),
}


def _city_today(key: str, city, today=None):
    """The city to forecast for `key` today: CITY_CHANGES wins once its date
    has arrived, otherwise whatever the office row says."""
    import datetime as _dt
    when_new = CITY_CHANGES.get(key)
    if not when_new:
        return city
    on, new_city = when_new
    today = today or _dt.date.today()
    return new_city if today >= _dt.date.fromisoformat(on) else city


def _workspace_client(token_file: str):
    """A client for a channel in another Slack workspace, or None if this
    machine doesn't hold that workspace's token."""
    path = Path.home() / ".config" / "recruiting-report" / token_file
    if not path.exists():
        return None
    import certifi, ssl
    from slack_sdk import WebClient
    return WebClient(token=path.read_text(encoding="utf-8-sig").strip(),
                     ssl=ssl.create_default_context(cafile=certifi.where()))


def post_offices(client, *, dry_run: bool, dfw_summary: dict | None = None,
                 only: str = "") -> int:
    """One forecast per city, one post per office channel. Never raises: a
    room that fails is logged and the rest still get theirs. Returns how
    many posts went out (or would have). `only` limits it to one office key
    (a late add whose room missed the 6am post, Joseph Delgado 2026-10-29)."""
    summaries = {"dfw": dfw_summary} if dfw_summary else {}
    sent, seen = 0, set()
    for key, city, chans, *rest in office_posts():
        if only and key != only:
            continue
        token_file = rest[0] if rest else ""
        label, lat, lon, tz = CITIES[city]
        if city not in summaries:
            try:
                summaries[city] = _summarize(_fetch_forecast(lat, lon, tz))
            except Exception as e:  # noqa: BLE001
                print(f"[weather] {label}: forecast fetch failed: {type(e).__name__}: {e}", flush=True)
                summaries[city] = None
        if not summaries[city]:
            continue
        msg = _build_message(summaries[city], label)
        for ch in chans:
            if ch in seen:            # two office keys, one room (Carlos, Khalil)
                continue
            seen.add(ch)
            if dry_run:
                print(f"----- would post to {ch} ({key}, {label}) -----\n{msg}", flush=True)
                sent += 1
                continue
            try:
                room_client = _workspace_client(token_file) if token_file else client
                if room_client is None:
                    print(f"[weather] {key} -> {ch} skipped: no {token_file} on this machine", flush=True)
                    continue
                _resp = room_client.chat_postMessage(channel=ch, text=msg)
                print(f"[weather] posted {label} to {ch} ({key}) ✓", flush=True)
                if ch == "C07J46MQNUX":   # Carlos 2026-10-22: pin his morning set
                    from automations.shared.slack_metrics_post import pin_message
                    pin_message(room_client, ch, _resp.get("ts"), log=print)
                sent += 1
            except Exception as e:  # noqa: BLE001
                print(f"[weather] {key} -> {ch} failed: {type(e).__name__}: {e}", flush=True)
    return sent


def main() -> int:
    ap = argparse.ArgumentParser(description="Post the daily DFW weather forecast "
                                             "to #alphalete-sales.")
    ap.add_argument("--dry-run", action="store_true",
                    help="Print the message instead of posting to Slack.")
    ap.add_argument("--offices-only", action="store_true",
                    help="Post to the ECO office rooms only -- not #alphalete-sales. "
                         "For a mid-day rollout after the 6am post already went.")
    ap.add_argument("--office", default="",
                    help="with --offices-only: post to this ONE office key's room "
                         "(e.g. joseph-delgado), not every office room again.")
    args = ap.parse_args()

    try:
        fc = _fetch_forecast()
    except Exception as e:
        print(f"[weather] forecast fetch failed: {type(e).__name__}: {e}", flush=True)
        return 1
    s = _summarize(fc)
    msg = _build_message(s)

    if args.dry_run:
        print("----- would post to #alphalete-sales -----")
        print(msg)
        print("------------------------------------------")
        post_offices(None, dry_run=True, dfw_summary=s)
        return 0

    if args.offices_only:
        from automations.shared import slack_metrics_post as smp
        n = post_offices(smp._client(), dry_run=False, dfw_summary=s,
                         only=args.office)
        print(f"[weather] offices only: {n} room(s) posted", flush=True)
        return 0
    try:
        from automations.shared import slack_metrics_post as smp
        client = smp._client()
        client.chat_postMessage(channel=smp.CHANNEL_ID, text=msg)
        # Raf 8/23: the forecast also lands in #alphalete-lvl1-chat (best-effort —
        # a broken mirror never fails the primary post).
        for _dst in smp.mirror_channels(smp.CHANNEL_ID):
            try:
                client.chat_postMessage(channel=_dst, text=msg)
            except Exception as e:      # noqa: BLE001
                print(f"[weather] mirror to {_dst} failed: "
                      f"{type(e).__name__}: {e}", flush=True)
    except Exception as e:
        print(f"[weather] Slack post failed: {type(e).__name__}: {e}", flush=True)
        return 1
    print("[weather] posted to #alphalete-sales ✓", flush=True)
    # THE ECO OFFICES, after Raf's room and never instead of it: a failure
    # here is logged per room and does not touch the post above.
    try:
        post_offices(client, dry_run=False, dfw_summary=s)
    except Exception as e:  # noqa: BLE001
        print(f"[weather] office fan-out failed: {type(e).__name__}: {e}", flush=True)
    # Mark the "Lucy Weather Forecast" Hub card green when the 6am job (or a manual
    # run) posts — it runs on its own job, not the 4am batch, so nothing else marks
    # it. Best-effort: never fail the post over a Hub write.
    try:
        from automations.day_orchestrator import hub_publish
        hub_publish.publish_done("weather_alert", "Lucy Weather Forecast",
                                 status="success")
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
