"""What a sale IS, and how it gets announced. Shared by every office.

LIFTED OUT OF alphalete_sales_board so an ICD's channel gets the same sale the
AO channel gets -- the same arithmetic and the same words -- rather than my
approximation of it. Megan 2026-09-12: "it should work exactly like the AO
workspace."

Nothing here knows whose office it is: no config, no channel, no sheet. That
is what lets it run on an ICD's laptop and on Lucy alike.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import zlib
from pathlib import Path
from typing import Dict, List, Optional

# Imports nothing itself, which is why it is safe on the ICD laptops' hot path.
from automations.shared.name_case import titlecase_name

METRICS = ("Int", "Int Up", "DTV", "NL")

# UPGRADES COUNT HERE. The board's Apps formula leaves Int Up out -- an upgrade
# is not a new unit -- and carrying that rule into the MESSAGE was wrong: the
# live post reads "Sydney A. 4 (2 Int, 1 IntUp, 1 DTV)". The board counts units
# sold; this counts everything a rep put up.
COUNTED = ("Int", "Int Up", "DTV", "NL")
METRIC_LABEL = {"Int": "Int", "Int Up": "Up", "DTV": "DTV", "NL": "NL"}

# THE HOUSE VOICE. "Heck yeah", "found the money", "Snicklepop", "Closers!!"
# and "WINNER" are what this company's channels already say when somebody
# sells, with the paw-print emoji currently doing the rounds (Megan,
# 2026-09-16).
#
# "x is a DAWGGGG" and the chilli are Megan's too (2026-09-16). The dawg line
# sits in the loud tiers where it belongs -- it is high praise, not a
# description of an ordinary Tuesday -- and once in the ordinary pool so a
# good day can still earn it.
#
# THE CHILLI IS DECORATION, NOT A SENTENCE. It first went in as "{first} is
# spicy", which is a line I wrote rather than one they say -- and it posted
# "Paris is spicy" into a live channel, where it reads as a remark about
# Paris rather than anything to do with a sale. Megan offered an EMOJI; an
# emoji is not a phrase, and turning one into a phrase is how an alert stops
# sounding like the room.
#
# THE MONEY SET -- :moneybag: :dollar: :money_with_wings: :heavy_dollar_sign:
# :money_mouth_face: -- is spread ACROSS the pools rather than stacked on any
# one line. Megan offered them on 2026-09-16; the point of more emoji is more
# variety, not more decoration per message.
#
# NO FRIES. It went in with the paws and came straight back out -- it carries
# a meaning in current slang that nobody wants attached to a rep's name, and
# neither we nor they would be there to explain it. Not a close call, and not
# one to relitigate: a test refuses it.
#
# "CLOSER", SINGULAR -- Megan was explicit. The line is about the one rep who
# just sold, not the room; the plural reads like a greeting to everybody and
# loses the point of naming somebody
# -- so the alerts say it too, rather than sounding like a system that showed
# up and started narrating.
HYPE_REGULAR = (
    "Heck yeah! {first} is on the board :fire:",
    "Snicklepop!! {first} is on the board :zap:",
    "{first} found the money! :dollar:",
    "{first} found their pony! :horse::dollar:",
    "{first} is on the board. Taking souls :fire:",
    "{first} closed it. The art of the deal :dollar:",
    "{first} is on the board. Tremendous :dollar:",
    "{first} caught another one :fishing_pole_and_fish::dollar: Gotta catch 'em all",
    "{first} closed it. Anyone can do the job, nobody does it like {first} :dollar:",
    "Closer!! {first} is on the board :fire:",
    "WINNER!! {first} is on the board :money_with_wings:",
    "{first} is on the board! Who's next :eyes::eyes::eyes:",
    "That's {first} on the board :100:",
    "{first} came to play :hot_pepper:",
    # ARABIC PHRASES THE SAME WAY AS SPANISH (Megan 2026-10-24: "they use
    # 'Yalla' a lot", habibi): English lines with a word or two the reps say.
    "Yalla!! {first} is on the board :fire:",
    "Mashallah habibi :dollar: {first} is on the board",
    "{first} is a DAWGGGG :dog:",
    "Another one for {first} :fire:",
    "{first} keeps going :chart_with_upwards_trend:",
    "{first} is on it :heavy_dollar_sign:",
    "{first} just put one on the board! :fire:",
    # RAZZING THE ROOM, not the seller (Megan, 2026-09-18: "we can Raz people
    # a little more"). Aimed at everybody else on purpose -- the person who
    # just sold is never the butt of it.
    #
    # And mostly NOT ending in "on the board", which is what made the older
    # lines sound alike however different their openers were.
    "{first} eating. Anybody else hungry :eyes:",
    "{first} went and did it. Rest of y'all good? :money_with_wings:",
    "Doors don't knock themselves. {first} :eyes:",
    "{first} said watch this :hot_pepper:",
    "{first} not waiting on anybody :dollar:",
    "Somebody check on {first}, they're cooking :fire:",
    "{first} doesn't miss :dart:",
    "{first} sold. Everybody else on break? :eyes:",
)

# LOUD, AND MORE THAN ONE OF THEM. These used to be a single line each, and
# they are the ones people see MOST -- on Box roughly two sales in three land
# here -- so one wording was the fastest thing in the system to go stale.
HYPE_LARGE = (
    "{first}, TELL US!! :fire::moneybag::fire:",
    "Heck YEAH {first}!! :hot_pepper::fire:",
    "{first} FOUND THE MONEY!! :moneybag::moneybag:",
    "{first} found a whale!! :whale::moneybag:",
    "YALLA {first}!! Habibi is cooking :fire::moneybag:",
    "Whale spotted :whale: {first} reeled it in :fishing_pole_and_fish::fire:",
    "Snicklepop!! {first} is rolling :zap::dollar:",
    "CLOSER!! {first} :fire::money_with_wings:",
    "WINNER!! {first} :paw_prints::fire:",
    "{first}!! Who's next :eyes::eyes::eyes:",
    "BIG DAWG {first} on the board!! :dog::fire:",
    "{first} is NOT playing today :hot_pepper::fire:",
    "{first} again?? Give somebody else a turn :money_with_wings::money_with_wings:",
    "{first} is running away with it :runner::dash:",
    "Whatever {first} had for breakfast, get some :fire:",
    "{first} is in their BAG :moneybag:",
    "{first} again. Somebody match it :money_with_wings::money_with_wings:",
    "{first} carrying this whole office :muscle:",
    "Anybody else knocking? Asking for {first} :eyes:",
    "{first} lapping the team :runner::dash:",
)

# The top tier SHOUTS THE NAME, which is the one bit of the old wording that
# was doing real work -- a rep's name in caps reads differently in a channel.
#
# THIS IS THE ONE TIER WITH NO RIBBING IN IT. "Don't get complacent" is funny
# after one sale and sour after somebody's best day of the month; the joke
# belongs where the day is ordinary, which is exactly where it lands.
HYPE_SUPER = (
    "{first}, PLEASE TELL US!!!! :money_mouth_face::fire:",
    "SNICKLEPOP!!! {first}!!! :zap::fire:",
    "HECK YEAH {first}!!! :fire::money_mouth_face::fire:",
    "{first} FOUND THE MONEY!!! :moneybag::100::moneybag:",
    "CLOSER!!! {first}!!! :money_with_wings::money_mouth_face::fire:",
    "WINNER!!! WINNER!!! {first} :paw_prints::money_mouth_face:",
    "{first}!!! WHO'S NEXT :eyes::eyes::eyes:",
    "{first} IS A DAWGGGG :dog::fire:",
    "{first} IS NOT HUMAN!! WOOF WOOF :dog::fire:",
    "SOMEBODY STOP {first} :money_with_wings::money_with_wings::money_with_wings:",
    "{first} BROKE THE BOARD :boom:",
    "{first} FOUND A WHALE!!! :whale::whale::moneybag:",
    "YALLA YALLA {first}!!! Mashallah :fire::moneybag::fire:",
    "WHALE ALERT :rotating_light::whale: {first} just landed the big one :fire:",
    "WHAT IS {first} DOING?!? :hot_pepper::fire:",
    "{first} ATE. Everybody else picking crumbs :fire:",
    "REST OF Y'ALL SEEING THIS?? {first} :money_with_wings::money_with_wings:",
)


# BOX SELLS CONTRACTS, NOT BOARD POSITIONS -- and the loud pools are shared by
# every campaign, so a line written for AT&T leaks into Box's channel. It
# happened twice in one evening: "is on the board!! Who's next" and then "BIG
# DAWG x on the board!!" (2026-09-16).
#
# DERIVED, NOT A SECOND COPY. A Box pool written out by hand is a second place
# to add every future line and the one that gets forgotten -- which is exactly
# how the AO board ended up a day behind this file. This rewrites the one
# phrase that does not travel, so anything added above reaches Box already
# saying the right thing.
def _as_contracts(lines: tuple) -> tuple:
    return tuple(l.replace("on the board", "closed one")
                  .replace("ON THE BOARD", "CLOSED ONE") for l in lines)


BOX_LARGE = _as_contracts(HYPE_LARGE)
BOX_SUPER = _as_contracts(HYPE_SUPER)


# --- THE GIF, FOR A DAY THAT IS ABOVE THE TOP TIER --------------------------
#
# Megan, 2026-09-16: "it should be for someone who goes ABOVE top tier only",
# and "I want to give you like 10 to cycle through".
#
# WHY NOT ON EVERY LOUD SALE. On Roshan's office nearly every contract clears
# the Huge bar -- Brianna alone put up six. A gif on each of those is Elmo on
# fire fifteen times before lunch, and it stops being funny at about the
# fourth. Above the top tier it fires for 3 reps out of 27 on a real day,
# which is the rate that keeps it an event.
#
# PASTE THE LINKS BELOW. Slack unfurls a giphy/tenor URL on its own line, so
# a gif is just a link under the sale -- no upload, no new permission. An
# EMPTY pool posts no gif at all, which is what ships until somebody chooses
# them: a placeholder link would post something nobody picked.
# STRIPPED TO THE STABLE FORM. Giphy hands out links carrying a v1.<token>
# segment from the browser session that copied them; the same gif serves
# identically without it, and the short form is the one that will still work
# in a year. Verified byte-for-byte before going in (767,721 either way).
HYPE_GIFS: tuple = (
    # Megan's picks, 2026-09-16. Elmo rise (aka Hellmo) first.
    "https://media.giphy.com/media/11qCjC856PSmnm/giphy.gif",
    "https://media.giphy.com/media/cNDDYP4TXmZ6WeAkgE/giphy.gif",
    "https://media.giphy.com/media/D5HM5xygFanAJDUNVq/giphy.gif",
    "https://media.giphy.com/media/9mZoOe2CWoeha/giphy.gif",
    "https://media.giphy.com/media/8MyXEVgue4ucw/giphy.gif",
    "https://media.giphy.com/media/sIV0wFDrsKNxe/giphy.gif",
    "https://media.giphy.com/media/3o85xC7kME8U5mXZpm/giphy.gif",
    "https://media.giphy.com/media/CTkWFZ1IDvsfS/giphy.gif",
    "https://media.giphy.com/media/vL7uCEylnzjHUHdMaP/giphy.gif",
    "https://media.giphy.com/media/S9uH1icPbUofFtQFkA/giphy.gif",
)


_GIF_LINE = re.compile(r"^https://media\.giphy\.com/media/[A-Za-z0-9]+/giphy\.gif$")


def slack_blocks(text: str):
    """(fallback_text, blocks) with every gif as a real IMAGE, or (text, None).

    A gif rides on its own line as a bare url and relied on Slack unfurling
    it. The ICD poster turns unfurling OFF on purpose -- Megan, 2026-09-13,
    because a preview of the sign-up form under every alert buried the two
    lines somebody had to act on -- so on 2026-09-19 Amarion's gif, the one
    the whole bar exists for, landed in #ambient-sales-1 as a blue link.

    An image block renders whatever the unfurl settings are, so previews stay
    off for everything else. ORDER IS KEPT: text before the gif, the gif, then
    anything after it. The fallback text (notifications, screen readers)
    drops the url, which is noise there.
    """
    lines = (text or "").split("\n")
    if not any(_GIF_LINE.match(l.strip()) for l in lines):
        return text, None
    blocks, chunk = [], []

    def _flush():
        body = "\n".join(chunk).strip()
        if body:
            blocks.append({"type": "section",
                           "text": {"type": "mrkdwn", "text": body}})
        chunk.clear()

    for line in lines:
        if _GIF_LINE.match(line.strip()):
            _flush()
            blocks.append({"type": "image", "image_url": line.strip(),
                           "alt_text": "celebration"})
        else:
            chunk.append(line)
    _flush()
    fallback = "\n".join(l for l in lines
                          if not _GIF_LINE.match(l.strip())).strip()
    return fallback or "celebration", blocks


def gif_for(name: str, day: dt.date, total: int) -> str:
    """One gif from the pool, chosen the same way the words are.

    Hashed on (rep, day, count) like the line above it, so a re-run repeats
    itself rather than showing a second gif for one sale. Empty pool -> "".
    """
    if not HYPE_GIFS:
        return ""
    seed = "gif|%s|%s|%d" % (name, day.isoformat(), total)
    return HYPE_GIFS[zlib.crc32(seed.encode("utf-8")) % len(HYPE_GIFS)]


# --- HOW MANY GIFS ONE ROOM MAY SEE IN A DAY --------------------------------
#
# Megan, 2026-09-16: "a channel should only see 2-3 gifs a day max."
#
# THE THRESHOLD ALONE CANNOT DO THIS. A rep who clears the bar stays above it
# for the rest of the day, so every later sale of theirs carries another gif.
# Brianna Scott's six sales would have been six gifs for one standout day.
#
# IT LIVES HERE, NOT IN THE ICD POSTER, because Raf's board posts these lines
# too -- through alphalete_sales_board, on a different machine -- and a cap
# that only one of them honours is not a cap. That is the same split that let
# the AO board sit a day behind this file on the wording itself.
GIF_BUDGET = 3
GIFS_SENT_PATH = (Path.home() / ".config" / "recruiting-report"
                  / "icd_gifs_sent.json")


def gifs_sent(day: dt.date, room: str) -> int:
    try:
        return int(json.loads(GIFS_SENT_PATH.read_text())
                   .get("%s|%s" % (day.isoformat(), room), 0))
    except (OSError, ValueError, AttributeError):
        return 0


def record_gifs(day: dt.date, room: str, n: int) -> None:
    """COUNTED ONLY WHEN ONE ACTUALLY WENT OUT. Counting at render time would
    spend the budget on a dry run, and a preview would silence the real
    thing."""
    if n <= 0:
        return
    key = "%s|%s" % (day.isoformat(), room)
    try:
        seen = json.loads(GIFS_SENT_PATH.read_text())
    except (OSError, ValueError):
        seen = {}
    seen[key] = int(seen.get(key, 0)) + n
    # WHICH gifs, not just how many -- so the next pick can skip them.
    urls = _PENDING_GIFS.pop(key, [])
    if urls:
        seen[key + "|gifs"] = list(seen.get(key + "|gifs") or []) + urls
        seen["last|" + room] = urls[-1]
    today = day.isoformat()
    seen = {k: v for k, v in seen.items()
            if k.startswith(today) or k.startswith("last|")}
    try:
        GIFS_SENT_PATH.parent.mkdir(parents=True, exist_ok=True)
        GIFS_SENT_PATH.write_text(json.dumps(seen, indent=2, sort_keys=True))
    except OSError:
        pass


# NO REPEATS IN A ROOM. Megan, 2026-09-21: "I've seen 2 gifs go out so far
# and they've been the exact same one." The pick is a hash of rep/day/total,
# so with ten gifs two big days collide one time in ten. The hash still picks
# the STARTING point (a re-run repeats itself); a gif this room already saw
# today -- or the last one it saw on any day -- is stepped past to the next.
_PENDING_GIFS: dict = {}


def _gifs_to_avoid(day: dt.date, room: str) -> set:
    try:
        seen = json.loads(GIFS_SENT_PATH.read_text())
    except (OSError, ValueError):
        return set()
    avoid = set(seen.get("%s|%s|gifs" % (day.isoformat(), room)) or [])
    if seen.get("last|" + room):
        avoid.add(seen["last|" + room])
    return avoid


def _fresh_gif(gif: str, avoid: set) -> str:
    if gif not in HYPE_GIFS:
        return gif
    start = HYPE_GIFS.index(gif)
    for step in range(len(HYPE_GIFS)):
        cand = HYPE_GIFS[(start + step) % len(HYPE_GIFS)]
        if cand not in avoid:
            return cand
    return gif


def within_budget(lines, day: dt.date, room: str):
    """(lines, how many gifs they carry) -- gif stripped past the allowance.

    The LINE always survives. A rep whose sale happens to be the fourth of
    the day still gets announced.
    """
    left = GIF_BUDGET - gifs_sent(day, room)
    avoid = _gifs_to_avoid(day, room)
    picked = []
    out, used = [], 0
    for line in lines:
        if "\n" in line:
            if left > 0:
                left -= 1
                used += 1
                head, gif = line.split("\n", 1)
                gif = _fresh_gif(gif.strip(), avoid)
                avoid.add(gif)
                picked.append(gif)
                line = "%s\n%s" % (head, gif)
            else:
                line = line.split("\n", 1)[0]
        out.append(line)
    key = "%s|%s" % (day.isoformat(), room)
    if picked:
        _PENDING_GIFS[key] = picked
    else:
        _PENDING_GIFS.pop(key, None)
    return out, used


# --- what a sale is MADE OF, per campaign -----------------------------------
# Every layer below used to read the four names above as if they were the only
# ones there are: the relay filtered its payload to them, post.py compared on
# them, and breakdown() rendered them. A Box sale has no Int and no NL, so it
# survived the reader, made it onto the wire, and arrived as {} -- the office
# would have watched a silent channel with nothing anywhere reporting a fault.
#
# So the metric names are a property of the CAMPAIGN, and everything that
# handles a sale asks for the shape rather than assuming AT&T's.


class Shape:
    """The metric names one campaign's sales come in, and how to say them."""

    # DOES THE STEP BEFORE A SALE MEAN ANYTHING FOR THIS CAMPAIGN? On AT&T a
    # credit check is one customer, one event, and the fast ping people
    # actually watch. Not every system counts that cleanly -- see _Box.
    presale_ping = True

    # The lines a sale gets, per loudness. AT&T's talk about "the board"; a
    # campaign whose product is not board-shaped says it its own way.
    regular_lines = HYPE_REGULAR
    large_lines = HYPE_LARGE
    super_lines = HYPE_SUPER

    def above_top(self, metrics: Dict[str, int]) -> bool:
        """A day so far past the top tier that it earns a gif.

        Each campaign answers for itself; the default is "never", so a
        campaign nobody has set a bar for simply never fires one rather than
        inheriting somebody else's idea of enormous.
        """
        return False

    def __init__(self, metrics, counted, label, money=()):
        self.metrics = tuple(metrics)
        self.counted = tuple(counted)   # what "how many sales" adds up
        self.label = dict(label)
        self.money = frozenset(money)   # dollars/volume -- never a count

    def total(self, metrics: Dict[str, int]) -> int:
        return sum(int(metrics.get(m, 0) or 0) for m in self.counted)

    def tier(self, metrics: Dict[str, int]) -> str:
        return "regular"

    def breakdown(self, metrics: Dict[str, int]) -> str:
        parts = []
        for k in self.metrics:
            n = int(metrics.get(k, 0) or 0)
            if not n:
                continue
            parts.append(("{:,}".format(n) if k in self.money
                          else "%d %s" % (n, self.label[k])))
        return ", ".join(parts)


class _Att(Shape):
    # THE GIF BAR: EIGHT SALES IN A DAY, counting Internet and wireless
    # TOGETHER. Set against real numbers on 2026-09-16, twice over.
    #
    # It started at twelve lines, reasoned across from Box's kWh bar -- and
    # kWh spread nothing like wireless lines do. Sixty-one AT&T rep-days on
    # the relay say the ceiling is a hard SIX lines: six was hit four times,
    # seven never. So twelve did not mean "hard", it meant never, and kash,
    # cyrus, carlos-b2batt and Raf's board were all quietly excluded from a
    # feature that exists.
    #
    # Dropping the NUMBER was not enough, because the metric was wrong. A big
    # AT&T day is spread across both columns, not stacked in one: Callisa
    # Flythe's 3 Internet and 5 wireless on 2026-09-15 is the biggest day in
    # the whole file and NO lines-only bar can see it. Counting the day whole
    # can, and lands at the rarity Box's bar already has -- one rep-day in
    # sixty-one (1.6%), against Box's one seller in twenty-seven.
    #
    # So: Box keeps 500,000 kWh, AT&T counts the day whole. Two campaigns
    # asked for a comparable thing in the units each actually sells in.
    LEGEND_TOTAL = 8

    def above_top(self, metrics):
        return (int(metrics.get("Int", 0) or 0)
                + int(metrics.get("NL", 0) or 0)) >= self.LEGEND_TOTAL

    def tier(self, metrics):
        """How loud this sale is, off its SHAPE rather than at random."""
        if int(metrics.get("Int", 0) or 0) > 0 and int(metrics.get("NL", 0) or 0) >= 5:
            return "super"
        if int(metrics.get("Int", 0) or 0) > 0 and int(metrics.get("NL", 0) or 0) >= 2:
            return "large"
        return "regular"


class _Nds(_Att):
    """NDS sells AT&T wireless and phones, plus some new Internet.

    (It read "no Internet, ever" until 2026-12-14. Tableau's NDS Product Sales
    Summary had NEW INTERNET for all 7 NDS offices that week, so new internet
    now counts in the total -- Megan. The tier and the gif bar still read
    lines only.)

    SAME THRESHOLDS AS EVERY OTHER OFFICE, minus the part NDS structurally
    cannot meet. Five lines is "super" and two is "large" on AT&T too; all
    that is dropped is the requirement that an Internet sale came with them,
    which an NDS rep can never have. One company, one bar -- read off the
    only metric they actually sell (Megan, 2026-09-15).

    WITHOUT THIS, EVERY NDS SALE IS "regular". Both of AT&T's loud tiers gate
    on Int > 0. Against Khalil Mansour's real grid, six of his seven reps
    came out ordinary while putting up 2 to 5 wireless lines each -- the same
    flat channel Box had, where a rep's best day sounds exactly like their
    quietest.

    WORTH WATCHING, said plainly: on that day all seven reps clear two lines,
    so all seven would be loud and none ordinary. A wireless sale tends to
    carry 2+ lines by nature. If his channel reads as wall-to-wall shouting
    after a week, the bar is the thing to move -- and it moves here, in one
    place, for one campaign.
    """

    # THE GIF BAR, ITS OWN, for the same reason the tier is. It is kept
    # explicit rather than inherited so a stray Internet number -- a column
    # that should always be zero for this campaign -- can never quietly push
    # an NDS rep over a bar their office cannot actually reach.
    #
    # Eight, matching AT&T's -- and for NDS the two are the same number,
    # because this campaign counts wireless only, so "the day counted whole"
    # IS the line count. UNTUNED, honestly: there are zero NDS rep-days of
    # sales on the relay so far (Khalil enrolled 2026-09-16 and is relaying
    # knocks only). Revisit once his office has sold for a week -- if their
    # ceiling sits below AT&T's, this is too high for them by the same
    # mistake twelve was for everyone.
    LEGEND_TOTAL = 8

    def above_top(self, metrics):
        return int(metrics.get("NL", 0) or 0) >= self.LEGEND_TOTAL

    def total(self, metrics):
        """Air + lines + new internet -- the NDS board's TOTALS
        (post._nds_scoreboard). New internet in since 2026-12-14 (Megan).
        Upgrades are not a sale here (Megan 2026-09-22, Carlos 2026-10-22),
        but "Int Up" carries them, so the plain sum put them back on every
        owner text: Jairo's 103 on 2026-10-26 had 4 in it."""
        return (int(metrics.get("Air", 0) or 0) + int(metrics.get("NL", 0) or 0)
                + int(metrics.get("Int", 0) or 0))

    def tier(self, metrics):
        lines = int(metrics.get("NL", 0) or 0)
        if lines >= 5:
            return "super"
        if lines >= 2:
            return "large"
        return "regular"


class _Box(Shape):
    """Box sells energy contracts: a count, an annual volume in kWh, and a
    term in months. No Int and no wireless lines, so AT&T's rule reads every
    Box sale as "regular" -- a rep closing six contracts and 142,950 kWh would
    have sounded exactly like one closing a single small one.

    THE VOLUME IS ENERGY, NOT MONEY. The order log's column is "Sales (All)
    kWH+Therms". A bare "51,000" reads as dollars to anyone glancing at it,
    and on a sales board that is the wrong number by three orders of
    magnitude, so the unit is always said.

    HOW LOUD IS DECIDED PER CONTRACT, NOT PER DAY. AT&T's tier reads the
    shape of a rep's whole day; Carlos Hidalgo's rule (2026-09-15) reads one
    contract -- "Big: 24 month contract / Huge: 24 month contract, 20k KWH +"
    -- which cannot be recovered from a day's totals. So the reader counts
    qualifying contracts as it goes and sends the counts. See
    servicecloud.contract_tier for the bar and for what it fires on.
    """

    # RYAN McSPADDEN, 2026-09-16: "Can we hold off on the before sale posts?
    # Box has a glitch where it makes us generate multiple contracts so the
    # posts would be way off."
    #
    # So the pre-sale count counts nothing real on Box -- one deal can leave
    # several draft contracts behind it. An alert whose number is wrong is
    # worse than no alert, because it costs the ones that are right their
    # credibility. Off for the CAMPAIGN, not just his office: the glitch is
    # Box's and Carlos sells the same product.
    #
    # THE SALE PING STAYS, and that is CONFIRMED rather than assumed. The
    # obvious worry was that duplicates reach the sold statuses too, which
    # would double a rep's count and inherit the same problem one step later.
    # Asked, 2026-09-16 -- Ryan: "No only one will go TPV passed thankfully".
    #
    # So a Box sale count is trustworthy as it stands, and nothing here should
    # start de-duplicating them: two contracts on one day for one rep are two
    # sales, and collapsing them on a resemblance would quietly cost somebody
    # a real one.
    presale_ping = False
    large_lines = BOX_LARGE
    super_lines = BOX_SUPER

    # "finished a contract", not "put one on the board" -- Ryan again: 'just
    # have it say "Omar just finished a contract!"'. Box sells contracts; the
    # board language is AT&T's.
    regular_lines = (
        "Heck yeah! {first} closed one :fire:",
        "Snicklepop!! {first} got one done :zap:",
        "{first} found the money! :moneybag:",
        "{first} found their pony! :horse::moneybag:",
        "{first} closed one. Taking souls :fire:",
        "{first} closed it. The art of the deal :moneybag:",
        "{first} closed one. Tremendous :moneybag:",
        "{first} caught another one :fishing_pole_and_fish::moneybag: Gotta catch 'em all",
        "{first} closed it. Anyone can do the job, nobody does it like {first} :moneybag:",
        "Closer!! {first} closed one :fire:",
        "WINNER!! {first} closed one :money_with_wings:",
        "{first} closed one! Who's next :eyes::eyes::eyes:",
        "That's another for {first} :100:",
        "{first} came to play :hot_pepper:",
        "Yalla!! {first} closed one :fire:",
        "Mashallah habibi :moneybag: {first} closed one",
        "{first} is a DAWGGGG :dog:",
        "Another contract for {first} :fire:",
        "{first} keeps going :chart_with_upwards_trend:",
        "{first} just closed one :heavy_dollar_sign:",
    )

    # THE GIF BAR. NOT a fourth tier -- Box has three, which is Carlos's rule
    # and stays that way. A rep past this still gets a HUGE line; the only
    # difference is a gif hangs under it.
    #
    # "The gifs should be SUPER HARD to get from lucy" (Megan, 2026-09-16),
    # and the first bar was not: 250,000 caught 3 reps of 27 on an ordinary
    # Wednesday. Measured against that same day --
    #
    #    250,000 kWh -> 3 reps     500,000 kWh -> 1 rep
    #    400,000 kWh -> 2 reps     750,000 kWh -> 0 reps
    #    4 huge      -> 1 rep      5 huge      -> 0 reps
    #
    # -- 500,000 in a day is the one that picks out a genuine standout and
    # nobody else. Brianna Scott's six sales and 610,000 kWh clear it; Kyara
    # Hurtado's 424,272, second best in the company, does not.
    LEGEND_VOLUME = 500000
    LEGEND_HUGE = 5

    def above_top(self, metrics):
        return (int(metrics.get("Volume", 0) or 0) >= self.LEGEND_VOLUME
                or int(metrics.get("Huge", 0) or 0) >= self.LEGEND_HUGE)

    def tier(self, metrics):
        if int(metrics.get("Huge", 0) or 0) >= 1:
            return "super"
        if int(metrics.get("Big", 0) or 0) >= 1:
            return "large"
        return "regular"

    def breakdown(self, metrics):
        """'3 sales - 78,406 kWh'. "3 Sales, 78406 Volume" reads like a
        spreadsheet, and the count has to read as a count."""
        sales = int(metrics.get("Sales", 0) or 0)
        volume = int(metrics.get("Volume", 0) or 0)
        parts = []
        if sales:
            parts.append("%d sale%s" % (sales, "" if sales == 1 else "s"))
        if volume:
            parts.append("{:,} kWh".format(volume))
        return " \u00b7 ".join(parts)


ATT = _Att(METRICS, COUNTED, METRIC_LABEL)
# The tier counts ride along as metrics so they cross the wire and survive the
# only-up merge like any other number. Neither is ever summed or shown.
BOX = _Box(("Sales", "Volume", "Big", "Huge"), ("Sales",),
           {"Sales": "Sales", "Volume": "Volume",
            "Big": "Big", "Huge": "Huge"})

# Keyed by the campaign name the office record carries. An office enrolled
# before campaigns existed has none, and AT&T is what it was.
NDS = _Nds(METRICS + ("Air",), COUNTED,
           dict(METRIC_LABEL, Air="Air"))   # Air rides along; COUNTED is unchanged
                                            # (Air is already inside Int Up)

class _Verizon(Shape):
    """Verizon Wireless (Optix, 2026-11-06): a sale is a house a rep marked
    "Sale Made - Wireless". One count, no lines -- Optix does not carry the
    line count; Credico's next-day Sales Verification does, and that is the
    sales BOARD, not this ping.

    NO PRE-SALE PING. "VZW Sale Started" exists, but it is the house's LATEST
    disposition, so it disappears when the sale completes and comes back if a
    rep re-opens one -- a count that moves both ways is not an alert anybody
    should trust until it has been watched on a real day.
    """
    presale_ping = False

    # LINES ARE THE COUNT (Megan 2026-11-06: "the number of emojis is the
    # number of lines"). The office's Slack tally gives one :drop_of_blood: per
    # line, and Credico counts lines too. "Sales" rides along for the Optix
    # path (a house marked Sale Made, line count unknown) but is not counted.
    def breakdown(self, metrics):
        n = int(metrics.get("Lines", 0) or 0)
        return "%d app%s" % (n, "" if n == 1 else "s") if n else ""   # Carlos: "every 🩸 is an app"


VERIZON = _Verizon(("Lines", "Sales"), ("Lines",), {"Lines": "Lines", "Sales": "Sales"})

SHAPES = {"b2b_box": BOX, "nds": NDS, "verizon": VERIZON}


def shape(campaign=None) -> Shape:
    return SHAPES.get(str(campaign or "").strip().lower(), ATT)


def metrics_for(agent: Dict) -> Dict[str, int]:
    """One SaraPlus rep row -> the four board numbers.

        Int    = Internet Sales - Internet Upgrades - AIA
        Int Up = Internet Upgrades + AIA
        DTV    = DTV Streaming
        NL     = Wireless Lines Sold

    SaraPlus's "Internet Sales" is a TOTAL that already contains the upgrades
    and the AIA units, so Int is what is left after both come out. ADDING the
    columns instead would count an upgrade twice.

    Floored at 0: a negative means SaraPlus revised a number down mid-day, and
    there is no way to show that.
    """
    internet = int(agent.get("internet_sales", 0) or 0)
    upgrades = int(agent.get("internet_upgrades", 0) or 0)
    aia = int(agent.get("aia_sales", 0) or 0)
    return {
        "Int": max(internet - upgrades - aia, 0),
        "Int Up": max(upgrades + aia, 0),
        "DTV": max(int(agent.get("dtv_streaming", 0) or 0), 0),
        "NL": max(int(agent.get("wireless_lines_sold", 0) or 0), 0),
        # AIR ON ITS OWN, as well as inside Int Up. NDS sells AT&T Air and
        # lines and needs Air / lines / upgrades as three sections with
        # upgrades outside the total (Megan, 2026-09-22). The AT&T shape
        # lists four metrics, so this key is dropped for AT&T offices at the
        # poster and nothing there changes; the NDS shape lists it.
        "Air": max(aia, 0),
    }


def rep_total(metrics: Dict[str, int], campaign=None) -> int:
    return shape(campaign).total(metrics)


def tier(metrics: Dict[str, int], campaign=None) -> str:
    return shape(campaign).tier(metrics)


def _first(name: str) -> str:
    """The first name, CASED. SaraPlus hands the grid over in caps, and a raw
    first name shouted "CALLISA keeps going" into the channel on 2026-09-14
    while the credit-check line two posts above it read "Callisa Flythe" --
    one rep, one sweep, two spellings. The casing belongs here, at the display
    layer: normalising it upstream would rewrite the relay's state keys and
    re-announce the whole day once. [[feedback_report_formatting_standard]]"""
    first = str(name or "").split()[0] if name else ""
    return titlecase_name(first) if first else ""


def short_name(name: str) -> str:
    """'JAYLEN (Ash) WALKER (Wk 2)' -> 'Jaylen Walker'. Full names, not
    initials -- Megan prefers ours to the other system's 'Jaylen W.'"""
    bare = " ".join(re.sub(r"\(.*?\)", " ", str(name or "")).split())
    return titlecase_name(bare) if bare else "?"


def hype(name: str, metrics: Dict[str, int], day: dt.date,
         campaign=None, avoid=None, alone: bool = True) -> str:
    """The line that announces one rep's new sale.

    The regular line is drawn from the pool by a HASH of (rep, day, count) --
    never at random. A sweep that has to be re-run then produces the SAME
    message instead of a second, differently-worded announcement of one sale.
    """
    sh = shape(campaign)
    t = sh.tier(metrics)
    # ABOVE THE TOP BAR IS AT LEAST THE TOP TIER. These two measure different
    # things, and on Box they disagreed completely: tier() counts flagged
    # contracts (Huge >= 1), above_top() measures kWh. Vianey Silva did 500,000
    # kWh in two contracts on 2026-09-17 with nothing flagged -- she cleared
    # the gif bar EXACTLY and came out "regular", so she got the plainest line
    # in the pool and no gif, on the biggest day anyone had.
    #
    # Read plainly, "above the top" cannot be less than "the top", so it
    # settles the tier rather than being gated by it. That also stops the
    # nonsense the old order allowed: a legendary gif stapled under an
    # ordinary sentence.
    legend = sh.above_top(metrics)
    if legend:
        t = "super"
    first = _first(name)
    if t == "super":
        pool, who = sh.super_lines or HYPE_SUPER, first.upper()
    elif t == "large":
        pool, who = sh.large_lines or HYPE_LARGE, first
    else:
        pool, who = sh.regular_lines or HYPE_REGULAR, first
        # In season (see _season for the dates): a share of the regular
        # sales say it, once a
        # post. Only where the ordinary pool is the house one -- Box words its
        # sales differently and keeps its own.
        festive = season_lines("sale", day)
        if (festive and pool is HYPE_REGULAR and SEASON_TAG not in set(avoid or ())
                and season_says_it(day, "%s|%s|%d" % (name, day.isoformat(), sh.total(metrics)))):
            pool = festive
    # THE SAME SALE ALWAYS GETS THE SAME WORDS. Hashed on (rep, day, count),
    # never random -- a sweep that has to be re-run then repeats itself
    # instead of announcing one sale twice in two different voices.
    seed = "%s|%s|%d" % (name, day.isoformat(), sh.total(metrics))
    idx = zlib.crc32(seed.encode("utf-8")) % len(pool)
    # NOT THE SAME SENTENCE TWICE IN ONE POST. The hash is per rep, so five
    # reps landing together can land on one line -- and on 2026-09-18 three of
    # five read "WHO'S NEXT :eyes::eyes::eyes:" one under the other. Megan:
    # "these were really redundant right in a row".
    #
    # STEPPING FORWARD THROUGH THE POOL, not re-hashing: the order stays
    # deterministic, so a re-run produces the same post rather than a new
    # arrangement of it, and every rep still gets their own hashed line
    # whenever nothing collides.
    taken = set(avoid or ())
    # THREE PASSES, degrading on purpose. A five-rep post can exhaust both
    # axes of a fourteen-line pool, and falling straight back to the hashed
    # index put "Hector is on it" and "Emily is on it" next to each other --
    # the exact thing this is for. Giving up the SHAPE first and the theme
    # only as a last resort means the repeat, when it is unavoidable, is the
    # least noticeable one available.
    for wants in (("family", "shape"), ("family",), ()):
        hit = None
        for step in range(len(pool)):
            candidate = pool[(idx + step) % len(pool)]
            fam, shp = line_key(candidate)
            if "family" in wants and fam in taken:
                continue
            if "shape" in wants and shp in taken:
                continue
            if not alone and solo_only(candidate):
                continue
            hit = (idx + step) % len(pool)
            break
        if hit is not None:
            idx = hit
            break
    line = pool[idx].format(first=who)
    # THE GIF RIDES UNDER THE TOP LINE, and only for a day past even that.
    if legend:
        gif = gif_for(name, day, sh.total(metrics))
        if gif:
            return "%s\n%s" % (line, gif)
    return line


# WHAT A LINE IS ABOUT, not which pool it came from.
#
# The pools deliberately share phrases across tiers -- "found the money" is in
# all three, louder each time -- so two reps in one post can read "Abe FOUND
# THE MONEY!!" and "Hector found the money!" from different pools. Different
# templates, same sentence, and Megan's word for it was the same as for the
# other two: "redundant".
#
# ORDERED, first match wins: the distinctive phrase has to beat the generic
# one, because most lines end in "on the board" and that is not what they are
# about.
LINE_FAMILIES = (
    ("found-money", ("found the money",)),
    ("tell-us", ("tell us",)),
    ("snicklepop", ("snicklepop",)),
    ("heck-yeah", ("heck yeah",)),
    ("closer", ("closer",)),
    ("winner", ("winner",)),
    ("whos-next", ("who's next",)),
    ("comfortable", ("no complacency", "not comfortable", "comfortable")),
    # WOOF belongs with DAWG: two dog lines in one post is the same joke
    # twice, whichever words carry it.
    ("dawg", ("dawg", "woof")),
    ("eating", ("eating", "hungry", "cooking", "breakfast")),
    ("went-and-did-it", ("went and did it",)),
    ("doors", ("doors don't knock",)),
    ("watch-this", ("watch this",)),
    ("not-waiting", ("not waiting on anybody",)),
    ("doesnt-miss", ("doesn't miss",)),
    ("not-playing", ("not playing today",)),
    ("give-a-turn", ("give somebody else a turn",)),
    ("running-away", ("running away with it",)),
    ("in-their-bag", ("in their bag",)),
    ("not-human", ("not human",)),
    ("somebody-stop", ("somebody stop",)),
    ("broke-board", ("broke the board",)),
    ("what-is-doing", ("doing?!?",)),
    ("came-to-play", ("came to play",)),
    ("another-one", ("another one",)),
    ("keeps-going", ("keeps going",)),
    ("is-on-it", ("is on it",)),
    ("hundred", (":100:",)),
    # Two whale lines in one post is the same joke twice (Megan 2026-10-23:
    # "add something about finding whales").
    ("whale", ("whale",)),
    ("yalla", ("yalla", "habibi", "mashallah")),
    # Last, and on purpose: nearly every line says this, so it is only the
    # subject when nothing more specific fits.
    ("on-the-board", ("on the board",)),
)


# AND THE SHAPE OF THE SENTENCE, separately from its theme.
#
# "Snicklepop!! Abe is on the board" and "Heck yeah! Caleb is on the board"
# are different themes and read as one message twice -- Megan: "too similar
# sounding". Six of the fourteen regular lines end the same way, so the theme
# check alone was never going to be enough.
# LINES THAT CLAIM NOBODY ELSE SOLD.
#
# Megan cut "{first} out here by themselves" with the reason that generalises
# to all of them: "won't make sense if posted in a group of sales". A post
# carrying five reps cannot also say the floor is empty -- it is visibly
# untrue two lines further down, and the razz lands as a mistake instead of a
# joke.
#
# So they are held back for a post with exactly ONE rep in it, where they are
# both true and at their sharpest.
SOLO_ONLY = (
    "everybody else on break",
    "carrying this whole office",
    "anybody else knocking",
    "everybody else picking crumbs",
)


def solo_only(template: str) -> bool:
    low = (template or "").lower()
    return any(c in low for c in SOLO_ONLY)


LINE_SHAPES = (
    ("board", ("is on the board", "on the board")),
    ("rolling", ("is rolling", "keeps going", "is on it")),
)


def line_shape(template: str) -> str:
    """The skeleton of a line, ignoring which words open it."""
    low = (template or "").lower()
    for shape_name, cues in LINE_SHAPES:
        if any(c in low for c in cues):
            return shape_name
    return "plain"


def line_key(template: str) -> tuple:
    """What makes two lines feel like the same line: theme AND shape."""
    return (line_family(template), line_shape(template))


def line_family(template: str) -> str:
    """The theme of a line, for deciding whether two say the same thing."""
    low = (template or "").lower()
    for family, cues in LINE_FAMILIES:
        if any(c in low for c in cues):
            return family
    return low.strip()[:24] or "other"


RECENT_LINES_PATH = (Path.home() / ".config" / "recruiting-report"
                     / "icd_recent_lines.json")

# How far back to remember. Long enough that a channel does not read as a
# stuck record across a busy half hour, short enough that a fourteen-line pool
# is never exhausted and forced to repeat anyway.
RECENT_KEEP = 6


def recent_lines(day: dt.date, room: str) -> List[str]:
    """Templates this room has already heard lately, newest first.

    TODAY AND YESTERDAY. The memory used to reset at midnight, so the first
    sale of a morning could echo the last one of the night before -- Roshan's
    channel read "AYLIN ATE. Everybody else picking crumbs" at 8:01 PM and
    "BRIANNA ATE. Everybody else picking crumbs" at 10:50 AM (Megan,
    2026-09-22: "same response back to back"). Back to back is what the room
    hears, whatever the date on the two posts.
    """
    try:
        data = json.loads(RECENT_LINES_PATH.read_text())
        today = list(data.get(day.isoformat(), {}).get(room) or [])
        before = list(data.get((day - dt.timedelta(days=1)).isoformat(), {})
                      .get(room) or [])
        return [str(x) for x in today + before][:RECENT_KEEP]
    except (OSError, ValueError, AttributeError):
        return []


def record_lines(day: dt.date, room: str, used) -> None:
    """Remember what just went out, so the next post does not echo it.

    THE COMPLAINT THIS ANSWERS came twice in an afternoon. First three of five
    lines in one post read "WHO'S NEXT :eyes::eyes::eyes:"; then, once that was
    fixed inside the post, two posts in a row both read "just put one on the
    board!". The line is hashed per rep, so nothing had ever looked at what the
    channel heard a minute ago. Megan, both times: "redundant".
    """
    used = [str(u) for u in (used or []) if u]
    if not used:
        return
    try:
        data = json.loads(RECENT_LINES_PATH.read_text())
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    per_day = data.setdefault(day.isoformat(), {})
    if not isinstance(per_day, dict):
        per_day = {}
        data[day.isoformat()] = per_day
    keep = (used + list(per_day.get(room) or []))[:RECENT_KEEP]
    per_day[room] = keep
    # Only today and yesterday -- this file must not grow forever.
    for old in [k for k in data if k < (day - dt.timedelta(days=1)).isoformat()]:
        data.pop(old, None)
    try:
        RECENT_LINES_PATH.parent.mkdir(parents=True, exist_ok=True)
        RECENT_LINES_PATH.write_text(json.dumps(data, indent=2, sort_keys=True))
    except OSError:
        pass


# NEW YEAR'S (Megan 2026-12-30: "we should add in some new years verbiage for
# lucy", then "add in some more funny ones too" and "the new year ones we
# should run for the first week of jan"). By the day the caller already has:
#
#   eve   December 31                 last-day-of-the-year talk
#   day   January 1 ONLY              "day one", "Happy New Year", "first of {year}"
#   week  January 1 through 7         new-year talk that is still true on the 6th
#
# January 1 hears day + week. Off again on its own on January 8th -- nothing
# to remember to remove. {year} is the year of that day, so "one more for
# {year}" on the 31st and "{year} is open" on the 1st are both true.
#
# {goal} in a call-out is the knock goal, doors an hour -- gap_callouts fills
# it from PACE_KNOCKS_PER_HOUR, so the sentence follows the goal if it moves
# (Megan 2026-12-30: "this should have our knock goal").
#
# A LINE GOES IN "week" ONLY IF IT IS TRUE ALL WEEK. "Day one" on January 5th
# is the kind of thing a rep screenshots.
#
# IN THIS FILE ON PURPOSE. sale_hype.py ships to the office computers; a new
# module they do not have would stop them at the next release. Everything the
# season needs is here, and gap_callouts / knocks_post read it from here.
#
# House rules hold: English with a Spanish phrase at most, mild enough for any
# room, Lucy talks ABOUT the reps, no drinks. Sale and first-sale lines never
# say "doors": business offices hear them too. Megan cut "New Year's Eve looks
# good on them" and the "Auld Lang Syne" call-out (2026-12-30) -- do not bring
# them back.
NEW_YEAR = {
    "eve": {
        "sale": (
            "{first} is on the board :tada: Closing out {year} the right way",
            "{first} found the money :dollar: One more for {year}",
            "{first} isn't waiting for midnight :fireworks: On the board now",
            "{first} closed it :sparkles: {year} isn't over till the board says so",
            "{first} is on the board :tada: Dropping sales before the ball drops",
            "{first} got the confetti early :confetti_ball: On the board",
            "{first} found the money :dollar: Midnight can wait",
        ),
        "first_sale": (
            "{first} is OTB 💰 First one up on the last day of {year} — who's next? 🎆",
            "{first} opens New Year's Eve 🎉💰 Last day of the year, first on the board. Who's next? 👀",
            "{first} is OTB 💰 Finishing {year} strong starts now. ¡Vamos! Who's next? 🔥",
            "{first} is OTB 💰 The party started early at the office 🥳 Who's next?",
        ),
        "callout": (
            "{names} — {m}+ min off the doors. The ball doesn't drop till midnight 🎆 The doors are open now 🚪",
            "{names}: {m}+ min without a dispo. Still time to put one more on the board in {year} 📋🎉",
            "Countdown check ⏱️ {names} — {m}+ min since a door. 10, 9, 8… knock something 🚪",
            "{names} — {m}+ min quiet. Don't leave it for next year 😅 ¡Ándale! 🚪",
            "{names} — {m}+ min, no dispo. Finger poppin' into the new year? 🤌🎆",
            "{names} — {m}+ min. The only thing dropping today is the ball, not the knocks 🎆🚪",
            "{names} — {m}+ min off the doors. Saving it all for the countdown? Wrong countdown ⏱️🚪",
            "{names} — {m}+ min quiet. Finger poppers don't get confetti 🤌🎊",
            "{names}: {m}+ min without a dispo. Party hat's on a little early 🥳 Doors first 🚪",
        ),
        "last_call": (
            "Last call of {year} 🔔 {names} still off the doors — finish the year strong, ¡dale! 🚪🎆",
            "Last call of the year 🔔 {names} — one more door before the ball drops 🚪🎉",
            "Last call of {year} 🔔 {names} — you've got all next year to rest. It starts at midnight 😅🚪",
        ),
        "last_call_all": (
            "Last call of {year} 🔔 Everybody's still knocking — that's how you close out a year 🎆💪",
            "Last call of the year 🔔 One more door before the ball drops, ¡dale! 🚪🎉",
            "Last call of {year} 🔔 Everybody's still knocking. The ball can wait 🎆🚪",
        ),
    },
    "day": {
        "sale": (
            "{first} is on the board :tada: {year} is open",
            "Happy New Year :fireworks: {first} is on the board",
            "{first} is on the board. Undefeated in {year} :trophy:",
        ),
        "first_sale": (
            "{first} is OTB 💰 First sale of {year} for the office 🎆 Who's next?",
            "Happy New Year 🎉 {first} puts the office on the board for the first time in {year}. Who's next? 👀",
            "{first} is OTB 💰 Undefeated in {year} so far 🏆 Who's next?",
        ),
        "callout": (
            "Happy New Year 🎉 {names} — {m}+ min since a door. {year} goals don't knock themselves 🚪",
            "{names} — {m}+ min quiet. Day one sets the tone 💪 ¡Ándale! 🚪",
            "{names} — {m}+ min, no dispo. Day one and already on a break? Bold strategy 😅🚪",
            "{names} — {m}+ min off the doors. 'New year, new me' was supposed to start today 👀🚪",
        ),
        "last_call": (
            "Last call 🔔 {names} still off the doors — finish day one of {year} strong, ¡dale! 🚪💰",
        ),
        "last_call_all": (
            "Last call 🔔 Everybody's still knocking on day one of {year} 🎆 Finish strong, ¡dale! 💪",
            "Last call 🔔 One more door on day one. That's how {year} starts 🚪💪",
        ),
    },
    "week": {
        "sale": (
            "{first} found the money :dollar: New year, same closer",
            "{first} didn't need a resolution :sparkles: On the board",
            "{first} closed it :dollar: {year} is off to a tremendous start",
            "{first} closed it :dollar: New year, who dis? Still {first}",
            "{first} is on the board :tada: That's one resolution handled",
            "{first} found the money :dollar: {year} looks good already",
        ),
        "first_sale": (
            "{first} is OTB 💰 New year, first one up. ¡Vamos! Who's next? 🔥",
            "{first} is OTB 💰 Resolution: get on the board. Done ✅ Who's next?",
            "{first} opens the day 💰 {year} keeps starting right. Who's next? 🔥",
        ),
        "callout": (
            "{names} — {m}+ min off the doors. New year, same doors 🚪 Go knock one 🎆",
            "{names}: {m}+ min without a dispo. That resolution lasted how long? 👀🚪",
            "{names}: {m}+ min without a dispo. Still writing the resolutions list? ✍️ Put '{goal} doors an hour' at the top 🚪",
            "{names} — {m}+ min quiet. Most resolutions last till February. This one's struggling already 😅🚪",
            "{names} — {m}+ min. Last year called 📞 It wants its finger poppin' back 🤌",
            "{names} — {m}+ min off the doors. New year, new you? Looking a lot like the old one 👀🚪",
            "{names} — {m}+ min, no dispo. Finger poppin' wasn't on the {year} goals list 🤌📋",
        ),
        "last_call": (
            "Last call 🔔 {names} — start the year the way you want to finish it 💪🚪",
            "Last call 🔔 {names} — the resolution said 'finish strong'. I read it 👀🚪",
        ),
        "last_call_all": (
            "Last call 🔔 Everybody's still knocking. Resolutions: 1, excuses: 0 💪🎆",
            "Last call 🔔 One more door. {year} is paying attention 🚪👀",
        ),
    },
}
NEW_YEAR_LAST_DAY = 7        # January 1 through this day of the month

# THE REST OF JANUARY, January 8 through 31 (Megan 2026-12-30: "what's the
# next holiday or some Jan verbiage we can use?"). No holiday to hang it on --
# Martin Luther King Jr. Day is not a joke day -- so it is the two things
# January is: resolutions that are or are not still standing, and football
# playoffs. No weather: the offices are in different cities and a cold-day
# line on a warm day is just wrong.
JANUARY = {
    "sale": (
        "{first} is on the board :fire: Still January, still closing",
        "{first} found the money :dollar: Resolution's still standing",
        "{first} closed it :football: Playoff mode",
        "{first} is on the board :football: That's a touchdown",
        "{first} found the money :dollar: {year} keeps getting better",
    ),
    "first_sale": (
        "{first} is OTB 💰 Opening drive, touchdown 🏈 Who's next?",
        "{first} is OTB 💰 January's not slowing them down. Who's next? 🔥",
    ),
    "callout": (
        "{names} — {m}+ min off the doors. It's the playoffs 🏈 Nobody wins from the bench 🚪",
        "{names}: {m}+ min without a dispo. Flag on the play 🚩 Delay of game. Go knock one 🚪",
        "{names} — {m}+ min quiet. Most resolutions quit in January. Don't let the knocking be one of them 😅🚪",
        "{names} — {m}+ min, no dispo. Timeout's over ⏱️ Back on the field 🚪",
        "{names} — {m}+ min. Finger poppin' during the playoffs? 🤌🏈",
        "{names} — {m}+ min off the doors. {goal} doors an hour was the resolution 👀 The year's still young 🚪",
    ),
    "last_call": (
        "Last call 🔔 {names} — two-minute drill ⏱️🏈 Finish strong, ¡dale! 🚪",
        "Last call 🔔 {names} — the resolution said every day. Today counts 💪🚪",
    ),
    "last_call_all": (
        "Last call 🔔 Everybody's still knocking. Playoff effort 🏈💪",
        "Last call 🔔 One more door. January's built on these 🚪💪",
    ),
}

# VALENTINE'S, February 1 through 14 (Megan 2026-12-30: "Feb1st-14th we should
# be doing valentines"). "day" is February 14 only. Kept workplace-mild: the
# love is for the board, the customers and the doors -- never rep to rep, and
# nothing about anybody's own love life. The one valentine anybody gets is
# Lucy herself, and you earn it on the board (Megan: "what about something
# about being Lucy's valentine").
VALENTINES = {
    "day": {
        "sale": (
            "Happy Valentine's Day :heart: {first} is on the board",
        ),
        "first_sale": (
            "Happy Valentine's Day ❤️ {first} is OTB 💰 Who's next?",
        ),
    },
    "season": {
        "sale": (
            "{first} is on the board :heart: The customers love them",
            "{first} found the money :dollar: Love at first pitch",
            "{first} closed it :cupid: Cupid's got nothing on that close",
            "Roses are red, violets are blue, {first} is on the board :rose: Who's next? You?",
            "{first} is on the board :love_letter: Sealed with a signature",
            "{first} found the money :dollar::heart: It's a match",
            "{first} is on the board :heart: Lucy's valentine today",
            "{first} closed it :cupid: Lucy's got a new valentine",
            "{first} found the money :dollar: Be my valentine? Lucy's asking :love_letter:",
        ),
        "first_sale": (
            "{first} is OTB 💰 First one up — the office loves to see it ❤️ Who's next?",
            "{first} is OTB 💘 Cupid hit the board early today. Who's next?",
            "Roses are red 🌹 the board was bare, {first} just fixed that. Who's next? 👀",
            "{first} is OTB 💰 Lucy's first valentine of the day 💘 Who's next?",
        ),
        "callout": (
            "{names} — {m}+ min off the doors. The doors miss you 💔🚪",
            "{names} — {m}+ min quiet. Playing hard to get with the neighborhood? 💘🚪",
            "{names} — {m}+ min, no dispo. Don't ghost the doors 👻💔",
            "{names} — {m}+ min. Finger poppin' isn't a love language 🤌💔",
            "{names} — {m}+ min off the doors. Somebody on this street is waiting to say yes 💘🚪",
            "{names}: {m}+ min without a dispo. Show the board some love ❤️📋 ¡Ándale!",
            "{names} — {m}+ min quiet. Want to be Lucy's valentine? It starts with a door 💌🚪",
            "{names}: {m}+ min without a dispo. Lucy's still looking for a valentine 👀💘 Go knock one 🚪",
            "{names}: {m}+ min without a dispo. Roses are red, violets are blue, the doors are right there and they're waiting on you 🌹🚪",
        ),
        "last_call": (
            "Last call 🔔 {names} — end the day on a love note. One more door 💌🚪",
            "Last call 🔔 {names} still off the doors — the board's a little heartbroken 💔 Finish strong, ¡dale!",
            "Last call 🔔 {names} — one more door and you're Lucy's valentine 💘🚪",
        ),
        "last_call_all": (
            "Last call 🔔 Everybody's still knocking. Love to see it ❤️💪",
            "Last call 🔔 One more door. Somebody's waiting to say yes 💘🚪",
            "Last call 🔔 Everybody's still knocking. Lucy's got a whole office of valentines ❤️💪",
        ),
    },
}
# SPRING (Megan 2026-12-30, asked what comes after Valentine's: "we can do all
# but president's day"). Same house rules. St. Patrick's has NO drinking
# lines -- it is luck, gold and green. Easter is the egg hunt and nothing
# else -- plus the white rabbit she asked for. Cinco de Mayo is a greeting,
# "cinco more doors" and tacos WITH LUCY (her ask: "I like when it's like
# lucy is talking to them"), no costume.
#
#   St. Patrick's     March 1-17 ("Happy St. Patrick's Day" on the 17th only)
#   March Madness     March 18 through the first Monday of April
#   Easter            the Thursday before through Easter Sunday, whenever it
#                     falls that year ("Happy Easter" on the Sunday only)
#   April Fools'      April 1
#   Cinco de Mayo     May 5
ST_PATRICKS = {
    "day": {
        "sale": (
            "Happy St. Patrick's Day :shamrock: {first} is on the board",
        ),
        "first_sale": (
            "Happy St. Patrick's Day ☘️ {first} is OTB 💰 Who's next?",
        ),
    },
    "season": {
        "sale": (
            "{first} found the pot of gold :rainbow::moneybag:",
            "{first} is on the board :four_leaf_clover: That's not luck, that's work",
            "{first} closed it :shamrock: Lucky customer",
            "{first} found the money :dollar: Somebody's wearing green",
            "{first} is on the board :four_leaf_clover: Volume negates luck",
        ),
        "first_sale": (
            "{first} is OTB 💰 First pot of gold of the day 🌈 Who's next?",
            "{first} is OTB 🍀 Luck had nothing to do with it. Who's next?",
        ),
        "callout": (
            "{names} — {m}+ min off the doors. The pot of gold is behind a door, not the rainbow 🌈🚪",
            "{names}: {m}+ min without a dispo. Waiting on luck? 🍀 Luck's waiting on a knock 🚪",
            "{names} — {m}+ min quiet. No green on the board, that's a pinch 🤏☘️",
            "{names} — {m}+ min, no dispo. Leprechauns don't finger pop 🤌🍀",
            "{names} — {m}+ min off the doors. Four-leaf clovers are rare. Doors aren't 🍀🚪",
            "{names} — {m}+ min. {goal} doors an hour makes its own luck 🍀🚪",
        ),
        "last_call": (
            "Last call 🔔 {names} — one more door. Could be the lucky one 🍀🚪",
            "Last call 🔔 {names} still off the doors — the gold's at the end of the day, not the rainbow 🌈 Finish strong, ¡dale!",
        ),
        "last_call_all": (
            "Last call 🔔 Everybody's still knocking. That's not luck 🍀💪",
            "Last call 🔔 One more door. Make your own luck 🍀🚪",
        ),
    },
}
MARCH_MADNESS = {
    "sale": (
        "{first} is on the board :basketball: Nothing but net",
        "{first} closed it :basketball: Buzzer-beater",
        "{first} found the money :dollar: Bracket's still perfect",
        "{first} is on the board :basketball: Survive and advance",
        "{first} closed it :trophy: Slam dunk",
    ),
    "first_sale": (
        "{first} is OTB 💰 Tip-off 🏀 First bucket of the day. Who's next?",
    ),
    "callout": (
        "{names} — {m}+ min off the doors. Nobody wins March from the bench 🏀🚪",
        "{names}: {m}+ min without a dispo. That's a timeout, not a halftime ⏱️ Back on the court 🚪",
        "{names} — {m}+ min quiet. Bracket's busted? The doors aren't 🏀🚪",
        "{names} — {m}+ min, no dispo. Full-court press, not full-court rest 😅🚪",
        "{names} — {m}+ min. Finger poppin' is a technical foul 🤌🏀",
        "{names} — {m}+ min off the doors. Survive and advance means the next door 🚪🏀",
    ),
    "last_call": (
        "Last call 🔔 {names} — clock's running down ⏱️ Buzzer-beater time 🏀🚪",
        "Last call 🔔 {names} — it's the final minutes. Leave it all on the court 🚪💪",
    ),
    "last_call_all": (
        "Last call 🔔 Everybody's still knocking. Championship effort 🏆🏀",
        "Last call 🔔 One more door. Survive and advance 🏀🚪",
    ),
}
EASTER = {
    "day": {
        "sale": (
            "Happy Easter :hatching_chick: {first} is on the board",
        ),
        "first_sale": (
            "Happy Easter 🐣 {first} is OTB 💰 Who's next?",
        ),
    },
    "season": {
        "sale": (
            "{first} found the golden egg :egg::dollar:",
            "{first} is on the board :rabbit: Hopped right to it",
            "{first} closed it :hatching_chick: Egg hunt's over, they found it",
            "{first} found the white rabbit :rabbit2::dollar:",
            "{first} followed the white rabbit straight to the money :rabbit2::dollar:",
        ),
        "first_sale": (
            "{first} is OTB 💰 First egg in the basket 🧺 Who's next?",
            "{first} is OTB 💰 Found the white rabbit first 🐇 Who's next?",
        ),
        "callout": (
            "{names} — {m}+ min off the doors. The eggs are hidden behind doors, not in the car 🥚🚪",
            "{names}: {m}+ min without a dispo. The egg hunt doesn't start itself 🐰🚪",
            "{names} — {m}+ min quiet. Hop to it 🐇🚪",
            "{names} — {m}+ min off the doors. Still looking for the white rabbit? 🐇 It's behind a door 🚪",
        ),
        "last_call": (
            "Last call 🔔 {names} — one more door. There's still an egg out there 🥚🚪",
            "Last call 🔔 {names} — one more door. The white rabbit's still out there 🐇🚪",
        ),
        "last_call_all": (
            "Last call 🔔 Everybody's still knocking. Baskets are filling up 🧺💪",
        ),
    },
}
APRIL_FOOLS = {
    "sale": (
        "Not an April Fools joke: {first} is on the board :dollar:",
        "{first} found the money :dollar: No joke",
    ),
    "first_sale": (
        "{first} is OTB 💰 Not a prank. Who's next? 👀",
    ),
    "callout": (
        "{names} have been knocking nonstop 🚪🔥 April Fools. {m}+ min without a door 👀",
        "{names} — {m}+ min off the doors. Tell me that's the April Fools joke 😅🚪",
        "{names}: {m}+ min without a dispo. The only prank today is that gap 👀🚪",
    ),
    "last_call": (
        "Last call 🔔 {names} — no joke, one more door 🚪💪",
    ),
    "last_call_all": (
        "Last call 🔔 Everybody's still knocking. No joke 💪🔥",
    ),
}
CINCO_DE_MAYO = {
    "sale": (
        "¡Cinco de Mayo! {first} is on the board :tada:",
        "{first} found the dinero :dollar: ¡Feliz Cinco de Mayo!",
        "{first} closed it :confetti_ball: Now go for cinco",
        "{first} is on the board :taco: Tacos with Lucy? You earned it",
        "{first} closed it :taco: Lucy's saving you a taco",
    ),
    "first_sale": (
        "{first} is OTB 💰 ¡Feliz Cinco de Mayo! Who's next? 🎉",
    ),
    "callout": (
        "{names} — {m}+ min off the doors. It's Cinco de Mayo, not Cinco de Break 😅🚪",
        "{names}: {m}+ min without a dispo. Cinco more doors, ¡ándale! 🚪🎉",
        "{names} — {m}+ min quiet. The fiesta's on the board 🎉📋 ¡Vamos!",
        "{names} — {m}+ min off the doors. Lucy says tacos are for closers 🌮🚪",
        "{names} — {m}+ min quiet. No doors, no tacos with Lucy 🌮🚪",
        "{names}: {m}+ min without a dispo. Lucy's holding your tacos till you knock 🌮🚪",
    ),
    "last_call": (
        "Last call 🔔 {names} — cinco more doors, ¡dale! 🚪🎉",
    ),
    "last_call_all": (
        "Last call 🔔 Everybody's still knocking. ¡Eso! Cinco more doors 🚪🎉",
        "Last call 🔔 Everybody's still knocking. Tacos with Lucy after this one 🌮💪",
    ),
}


def _easter(year: int) -> dt.date:
    """Easter Sunday of `year` (the usual Gregorian reckoning). It moves by
    more than a month from year to year, so it is worked out, never typed."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    g = (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return dt.date(year, month, day + 1)


def _first_monday_of_april(year: int) -> int:
    """Day of the month: the college championship is that Monday, give or
    take, and March Madness lines stop with it."""
    return 1 + (7 - dt.date(year, 4, 1).weekday()) % 7


# Put in `avoid` once a post has had its seasonal sale line: one a post, so
# five reps landing together do not all say the same holiday thing.
SEASON_TAG = "season"
NEW_YEAR_TAG = SEASON_TAG


def _season(day) -> tuple:
    """(pools, always, one_in) for `day`, or ((), False, 0) out of season.

    pools    the dicts whose lines are true today
    always   what an office hears once a day (first sale, last call) is
             seasonal for certain: the holiday itself
    one_in   how much of the rest is seasonal -- 2 is every other, 3 a third.
             The short seasons run hotter; a month of every-other is a rerun.

    ONE TABLE OF DATES. A new season is a dict above and a row here.
    """
    try:
        m, d = day.month, day.day
    except AttributeError:
        return (), False, 0
    if (m, d) == (12, 31):
        return (NEW_YEAR["eve"],), True, 2
    if (m, d) == (1, 1):
        return (NEW_YEAR["day"], NEW_YEAR["week"]), True, 2
    if m == 1 and d <= NEW_YEAR_LAST_DAY:
        return (NEW_YEAR["week"],), False, 2
    if m == 1:
        return (JANUARY,), False, 3
    if (m, d) == (2, 14):
        return (VALENTINES["day"], VALENTINES["season"]), True, 3
    if m == 2 and d <= 13:
        # The 13th too: in a year the 14th is a Sunday it is the last day out.
        return (VALENTINES["season"],), d == 13, 3
    if (m, d) == (3, 17):
        return (ST_PATRICKS["day"], ST_PATRICKS["season"]), True, 3
    if m == 3 and d < 17:
        return (ST_PATRICKS["season"],), False, 3
    # A ONE-DAY HOLIDAY OWNS ITS DAY: on April 1 she is not also talking
    # brackets. Easter goes first -- some years it IS April 1.
    to_easter = (_easter(day.year) - dt.date(day.year, m, d)).days
    if to_easter == 0:
        return (EASTER["day"], EASTER["season"]), True, 2
    if 1 <= to_easter <= 3:
        # Thursday, Friday, Saturday. Saturday is the last day most offices
        # are out before it, so that day is certain too.
        return (EASTER["season"],), to_easter == 1, 2
    if (m, d) == (4, 1):
        return (APRIL_FOOLS,), True, 2
    if (m, d) == (5, 5):
        return (CINCO_DE_MAYO,), True, 2
    if (m == 3 and d >= 18) or (m == 4 and d <= _first_monday_of_april(day.year)):
        return (MARCH_MADNESS,), False, 3
    return (), False, 0


def season_lines(kind: str, day) -> tuple:
    """Lucy's seasonal sentences of one `kind` for `day`, with the year
    already written in -- or () out of season, which is how callers know to
    say what they always say."""
    pools, _, _ = _season(day)
    out = []
    for pool in pools:
        out.extend(pool.get(kind, ()))
    return tuple(t.replace("{year}", str(day.year)) for t in out)


def season_says_it(day, seed: str) -> bool:
    """Is THIS sale or call-out a seasonal one? A fixed share of the seeds,
    always the same ones: the season is a flavour, not the only thing she
    says, and a re-run says the same thing it said the first time."""
    _, _, one_in = _season(day)
    if not one_in:
        return False
    return zlib.crc32(("ny|" + seed).encode("utf-8")) % one_in == 0


def season_once_a_day(kind: str, day, seed: str) -> tuple:
    """For what an office hears ONCE a day (first sale, last call): always
    seasonal on the holiday itself, a share of the days around it -- a week of
    the same two sentences is a rerun."""
    lines = season_lines(kind, day)
    if not lines:
        return ()
    _, always, _ = _season(day)
    return lines if (always or season_says_it(day, seed)) else ()


# The names the first version shipped with (2026-12-30).
new_year_lines = season_lines
new_year_once_a_day = season_once_a_day


# FIRST SALE OF THE DAY FOR THE OFFICE (Megan 2026-10-07: "I like 1st sale
# call out and back to back sale call out"). Reps say it themselves -- "I'm
# tryna get otb" -- so the first one on the board gets told so, once a day,
# ahead of the regular hype line.
FIRST_SALE_LINES = (
    "{first} is OTB 💰 First one up for the office today — who's next? 🔥",
    "And we're on the board 📋💰 {first} opens the day. ¡Vamos! Who's next? 👀",
    "First blood 🩸💰 {first} gets the office on the board. Everybody else: your move 🚪",
    "{first} just broke the seal 💰 Day's open. ¡Dale! Who's riding with them? 🔥",
    "{first} opened the day 💅💰 OTB. Everybody else, it's giving 'who's next' 👀",
    "{first} is OTB 💰 Undeniable proof. Who's next? 👀",
    "{first} is OTB 💰 You have to start to be great — day's started. Who's next? 🔥",
    "{first} is OTB 💰 Win the day starts now 💪 Who's next?",
    "{first} is OTB 💰 Committed first, figured it out. Who's next? 👀",
    "{first} is OTB 💰 Step one: prove it's possible. Done. Who's next? 🔥",
    "{first} is OTB 💰 That's my ninja way. Who's next? 🥷",
    "{first} is OTB 💰 It's not bragging if it's true. Who's next? 👀",
    "{first} is OTB 💰 Honoring the partnership 🤝 Who's next?",
    "{first} is OTB 💰 Yalla habibi, let's go — the day's open 🔥",
)
# BACK TO BACK: the same rep again inside BACK_TO_BACK_MIN of their last one.
BACK_TO_BACK_MIN = 30
BACK_TO_BACK_LINES = (
    "{first} again?! Two in {n} min 🔥🔥 {first} está on fire — somebody check the water 🚒",
    "Back to back 💰💰 {first}, {n} minutes apart. That's a heater 🔥 Keep it rolling ¡dale!",
    "{first} is cooking 👨‍🍳🔥 Two sales in {n} min. Nobody touch the stove",
    "Oh it's a streak now 🔥 {first} — two in {n} min. ¡Eso! Who's next to run one back? 👀",
    "Two in {n} min 🔥 {first} said one more and meant it 💪",
    "Two in {n} min 🔥🔥 {first} is 10X-ing it. Keep going!",
    "Two in {n} min 🔥 {first} is out here taking souls",
    "{first} is evolving 🔥 Two in {n} min",
    "Two in {n} min 🥷 Shadow clone jutsu? Believe it! {first}",
    "Two in {n} min 🔥 {first} is not leaving",
    "Two in {n} min 🔥 Mashallah {first}, yalla keep it rolling",
)
SALE_TIMES_PATH = (Path.home() / ".config" / "recruiting-report"
                   / "icd_sale_times.json")


def _sale_times(day: dt.date) -> Dict:
    try:
        data = json.loads(SALE_TIMES_PATH.read_text())
        d = data.get(day.isoformat()) or {}
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def last_sale_at(day: dt.date, room: str, rep: str) -> Optional[dt.datetime]:
    """When this rep's previous sale was announced in this room today."""
    raw = ((_sale_times(day).get(room) or {}).get(rep) or "")
    try:
        return dt.datetime.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def record_sale_times(day: dt.date, room: str, reps, now: dt.datetime) -> None:
    """Remember when each of these reps last sold, for back-to-back. Today's
    day only is kept, so the file never grows."""
    try:
        data = json.loads(SALE_TIMES_PATH.read_text())
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data = {day.isoformat(): data.get(day.isoformat()) or {}}
    per_room = data[day.isoformat()].setdefault(room, {})
    for rep in reps:
        per_room[rep] = now.isoformat(timespec="seconds")
    try:
        SALE_TIMES_PATH.parent.mkdir(parents=True, exist_ok=True)
        SALE_TIMES_PATH.write_text(json.dumps(data, indent=2, sort_keys=True))
    except OSError:
        pass


def first_sale_line(name: str, day: dt.date, room: str = "") -> str:
    seed = "first|%s|%s" % (room or "-", day.isoformat())
    pool = season_once_a_day("first_sale", day, seed) or FIRST_SALE_LINES
    return pool[zlib.crc32(seed.encode("utf-8")) % len(pool)].format(first=_first(name))


def back_to_back_line(name: str, minutes: int, day: dt.date, room: str = "") -> str:
    seed = "b2b|%s|%s|%s|%d" % (room or "-", day.isoformat(), _first(name), minutes)
    pool = BACK_TO_BACK_LINES
    return pool[zlib.crc32(seed.encode("utf-8")) % len(pool)].format(
        first=_first(name), n=max(1, int(minutes)))


def hype_batch(reps, sales, day, campaign=None, show=None,
               room=None, office_first: bool = False,
               now: Optional[dt.datetime] = None) -> List[str]:
    """One line per rep, repeating neither inside the post nor after it.

    `office_first`: this post carries the office's FIRST sale of the day, so
    the first rep's line is the first-sale line. `now` (with `room`) turns on
    back-to-back: a rep whose previous sale in this room was inside
    BACK_TO_BACK_MIN gets the streak line instead of a regular one.

    The caller used to build these with a comprehension, which cannot know
    what the line before it said -- nor what the channel heard a minute ago.
    `room` is the destination, so two offices are never rationed against each
    other's wording.
    """
    sh = shape(campaign)
    out = []
    # START FROM WHAT THIS ROOM ALREADY HEARD TODAY, so consecutive posts read
    # differently too, then add each line as it is chosen.
    used = set(recent_lines(day, room) if room else ())
    fresh = []
    for i, rep in enumerate(reps):
        metrics = (sales or {}).get(rep) or {}
        name = show(rep) if show else rep
        if office_first and i == 0:
            out.append(first_sale_line(name, day, room or ""))
            continue
        if room and now is not None:
            prev = last_sale_at(day, room, rep)
            if prev is not None:
                gap = int((now - prev).total_seconds() // 60)
                if 0 <= gap <= BACK_TO_BACK_MIN:
                    out.append(back_to_back_line(name, gap, day, room))
                    continue
        line = hype(name, metrics, day, campaign, avoid=used,
                    alone=len(reps) == 1)
        # Record the TEMPLATE, not the formatted line: two different reps
        # filling the same sentence is exactly what this is for.
        t = sh.tier(metrics)
        if sh.above_top(metrics):
            t = "super"
        pool = ({"super": sh.super_lines or HYPE_SUPER,
                 "large": sh.large_lines or HYPE_LARGE}.get(
                     t, sh.regular_lines or HYPE_REGULAR))
        first = _first(name)
        if any(line.split("\n")[0] == tpl.format(first=first)
               for tpl in season_lines("sale", day)):
            used.add(SEASON_TAG)         # this post has had its seasonal line
        for tpl in pool:
            filled = tpl.format(first=first.upper() if t == "super" else first)
            if line.split("\n")[0] == filled:
                fam, shp = line_key(tpl)
                used.add(fam)
                fresh.append(fam)
                # The SHAPE is remembered only for THIS post: forbidding it
                # across a whole afternoon would strip out most of the pool.
                used.add(shp)
                break
        out.append(line)
    if room and fresh:
        record_lines(day, room, fresh)
    if room and now is not None and reps:
        record_sale_times(day, room, list(reps), now)
    return out


def breakdown(metrics: Dict[str, int], campaign=None) -> str:
    """'2 Int, 1 Up' -- only the buckets that actually moved."""
    return shape(campaign).breakdown(metrics)
