"""The leaderboard text, the hype line, and where each of them goes.

TWO ROOMS, TWO CADENCES (from the system this ports):
  * Knocking Chat A-Players -- the full leaderboard on EVERY sweep that found
    a new sale, so the room watches the day fill in (was Alphalete Partners
    until Raf moved it, 2026-09-28);
  * Alphalete Lvl 1's   -- the same leaderboard ONCE a day, at the end of
    selling (Mon-Fri 8:00pm, Sat 4:00pm). The reps get one clean scoreboard,
    not thirty running updates.

Slack (#alphalete-sales) carries two different things: a hype line per new
sale, and a heads-up when a rep's RECORDS count moves. A record is a credit
check -- one step before a confirmed sale -- so it is early news, not a sale,
and it is deliberately never written to the board.

THE HYPE TIER is picked off the shape of the sale, not at random:
    super   an Int sale AND 5+ new lines
    large   an Int sale AND 2+ new lines
    regular everything else
The regular line is drawn from a pool, but by a HASH of (rep, day, count) --
never a random draw. A sweep that has to be re-run then produces the same
message instead of a second, differently-worded announcement of one sale.

NOTHING HERE SENDS ON A DRY RUN, and dry_run is the default everywhere. The
group is still RESOLVED on a dry run, because membership churn is the half most
likely to be wrong and a preview that skipped it would prove nothing.
"""
from __future__ import annotations

import datetime as dt
import zlib
from typing import Dict, List, Optional, Sequence

from automations.alphalete_sales_board import config as C
from automations.shared import name_case
from automations.shared import sale_hype as _H
# The wording lives in ONE place -- icd_alerts posts the same sentence.
from automations.shared.credit_check_line import records_line  # noqa: F401

METRIC_LABEL = {"Int": "Int", "Int Up": "Up", "DTV": "DTV", "NL": "NL"}

# UPGRADES COUNT HERE. The board's Apps formula leaves Int Up out -- an upgrade
# is not a new unit -- and I first carried that rule into the message, which was
# wrong: the live post reads "Sydney A. 4 (2 Int, 1 IntUp, 1 DTV)" and
# "INT: 19 / Upgrades: 2 / DTV: 2 / NL's: 0 / TOTALS: 23", i.e. 19+2+2+0.
# The board counts units sold; this message counts everything a rep put up.
# (Megan's screenshot of the live post, 2026-08-26.)
COUNTED = ("Int", "Int Up", "DTV", "NL")

FIRE = "\U0001F525"      # the real emoji, not ':fire:' -- iMessage shows text
TROPHY = "\U0001F3C6"
GOLD = "\U0001F947"

# THE LINES LIVE IN shared/sale_hype.py, NOT HERE.
#
# They were lifted out of this file so an ICD's channel would say the same
# thing the AO channel says -- and then a copy was left behind, which is
# exactly what that move was meant to prevent. On 2026-09-16 the pool went
# from five lines to twenty-eight in the house voice, and this file did not
# move: the AO board would have carried on with the old five while every ICD
# office got the new ones.
#
# Re-exported rather than deleted so anything importing N.HYPE_REGULAR still
# works, and so there is one place to change the wording.
HYPE_REGULAR = _H.HYPE_REGULAR


def _first(name: str) -> str:
    """CASED -- the unmatched reps reach these lines straight off SaraPlus, in
    caps. [[feedback_report_formatting_standard]]"""
    first = str(name or "").split()[0] if name else ""
    return name_case.titlecase_name(first) if first else ""


def rep_total(metrics: Dict[str, int]) -> int:
    return _H.rep_total(metrics)


def tier(metrics: Dict[str, int]) -> str:
    return _H.tier(metrics)


def hype(name: str, metrics: Dict[str, int], day: dt.date) -> str:
    """One rep's new sale, in the company's words.

    THE AO BOARD IS AT&T, so it takes the default campaign -- the same lines
    Kash's and Cyrus's offices get. Box's contract wording is chosen by the
    campaign, not by which file asked.
    """
    return _H.hype(name, metrics, day)


def hype_batch(reps, sales, day):
    """A whole post's worth of lines, none of them saying the same thing.

    RAF'S BOARD POSTS EACH LINE AS ITS OWN SLACK MESSAGE, and Slack groups
    them under one timestamp -- so two reps landing on one line read exactly
    like a repeat, which is what they are. On 2026-09-18 "Ian said watch
    this" sat directly under "Jacari said watch this".

    The ICD poster was given this an hour earlier and this file was not, which
    is the same one-place-not-the-other that has cost a day at a time all
    week. Same campaign default as hype() above: the AO board is AT&T.
    """
    return _H.hype_batch(reps, sales, day, room="ao-board")


def short_name(name: str) -> str:
    """'Jaylen (Ash) Walker (Wk 2)' -> 'Jaylen Walker' -- drop the board's week
    and status suffixes, keep the whole name. We show full names; the other
    system abbreviates to 'Jaylen W.' and Megan prefers ours (2026-08-26)."""
    import re
    bare = " ".join(re.sub(r"\(.*?\)", " ", str(name or "")).split())
    return name_case.titlecase_name(bare) if bare else "?"


def _line(name: str, m: Dict[str, int], label: str = "") -> str:
    """'Hank Tran 1 (1 Up)', or 'Hank Tran 1 (AT&T: 1 Up)' with a label --
    on a board that also carries Spectrum, every line says which (Megan
    2026-12-14: "for hank we should label that At&t since we're labeling
    Spectrum")."""
    parts = ["%d %s" % (int(m[k]), METRIC_LABEL[k])
             for k in ("Int", "Int Up", "DTV", "NL") if int(m.get(k, 0))]
    head = "%s %d" % (short_name(name), rep_total(m))
    if not parts:
        return head
    return "%s (%s%s)" % (head, label + ": " if label else "", ", ".join(parts))


def leaderboard(today: Dict[str, Dict[str, int]], fired: Sequence[str],
                week_to_date: Optional[int] = None,
                missing: Sequence[Dict] = (),
                goal: Optional[int] = None,
                flag_missing: bool = True,
                teams=None,
                stats=(),
                spectrum=None,
                spectrum_fired: Sequence[str] = ()) -> str:
    """The scoreboard both chats get.

    `spectrum` (spectrum_slack.read_today rows, or None) adds Raf's Spectrum
    sales, counted off the reps' own #alphalete-sales posts (Megan
    2026-12-14). They sit in the rep list like anyone else's, marked
    Spectrum; get their own Spectrum INT / TV / NL's lines under the AT&T
    ones; count toward their team; and TOTALS becomes AT&T + Spectrum.
    None = no Spectrum block at all, which is every other office -- and
    Raf's too on a tick where Slack could not be read. `spectrum_fired` =
    the lines (spectrum_slack._key) that moved since the last read.

    OUR layout -- full names, the breakdown always shown, the weekly goal --
    which Megan prefers to the other system's (2026-08-26). What was taken from
    that system's live post is the ARITHMETIC, not the look: see COUNTED.

    `fired` are the reps whose count moved on THIS sweep; they carry the flame.

    `teams` (a weekly_knock_dispositions.teams.TeamBook, or None) adds one
    line per team under TOTALS (Megan 2026-09-19) -- the same Team column on
    the sales board that splits the knock boards. None = no team block.
    """
    # Score only, and Python's stable sort keeps SaraPlus's order inside a tie,
    # so the bottom of the board doesn't reshuffle every time somebody scores.
    rows = [(rep, m) for rep, m in today.items() if rep_total(m) > 0]
    # WHO SEES THE ROSTER PROBLEM (Megan 2026-08-26): only the partners. A rep
    # with no board row still appears in the players' chats and still counts --
    # his sale is his sale -- he just appears as an ordinary line, because
    # "wasn't on the board, added" is admin, and admin in the players' chat is
    # noise they can do nothing about. Dropping him instead would have been the
    # other failure: a scoreboard whose total is quietly short one rep.
    if not flag_missing:
        rows += [(i.get("sara_name", "?"), i.get("metrics") or {})
                 for i in missing]
        missing = ()
    rows.sort(key=lambda kv: -rep_total(kv[1]))

    # A board with a Spectrum block names the campaign on every rep line;
    # every other board (each ICD office's) keeps its lines as they were.
    att = "AT&T" if spectrum is not None else ""
    ranked = []
    for rep, m in rows:
        line = _line(rep, m, att)
        if rep in set(fired):
            line += " " + FIRE
        ranked.append((rep_total(m), line))
    spec = []
    if spectrum is not None:
        from automations.alphalete_sales_board import spectrum_slack as SS
        spec = [e for e in SS.resolve(spectrum, teams) if _spec_total(e)]
        for e in spec:
            line = _spectrum_line(e)
            if e["key"] in set(spectrum_fired or ()):
                line += " " + FIRE
            ranked.append((_spec_total(e), line))
    # One ranking for everybody who sold, AT&T ahead of Spectrum on a tie
    # (stable sort), so the top of the post still reads highest first.
    ranked.sort(key=lambda t: -t[0])
    lines = [line for _n, line in ranked]

    for item in missing:
        lines.append("%s %s - %s" % (
            _line(item.get("sara_name", "?"), item.get("metrics") or {}, att),
            FIRE, item.get("status") or "not on the board"))

    counted = rows + [(i.get("sara_name", "?"), i.get("metrics") or {})
                      for i in missing]
    totals = {k: sum(int(m.get(k, 0)) for _r, m in counted)
              for k in ("Int", "Int Up", "DTV", "NL")}
    lines.append("")
    # Next to Spectrum's lines the AT&T ones say so -- in Megan's words,
    # 2026-12-14: "AT&T INT / AT&T Upgrades / DTV / AT&T NL's". DTV keeps
    # its own name.
    pre = att + " " if att else ""
    lines.append("%sINT: %d" % (pre, totals["Int"]))
    lines.append("%sUpgrades: %d" % (pre, totals["Int Up"]))
    lines.append("DTV: %d" % totals["DTV"])
    lines.append("%sNL's: %d" % (pre, totals["NL"]))
    att_total = sum(totals[k] for k in COUNTED)
    if spectrum is None:
        lines.append("%s TOTALS: %d" % (TROPHY, att_total))
    else:
        # Megan 2026-12-14: "a section that says Spectrum NLs INT", then
        # "Totals should be 'Total Units'. Then have AT&T Total: / Spectrum
        # Total:". TV only on a day somebody sold it -- it is rare, and a zero
        # line every day is noise nobody asked for.
        st = {k: sum(e[k] for e in spec) for k in ("Int", "TV", "NL")}
        spec_total = sum(st.values())
        lines.append("")
        lines.append("Spectrum INT: %d" % st["Int"])
        if st["TV"]:
            lines.append("Spectrum TV: %d" % st["TV"])
        lines.append("Spectrum NL's: %d" % st["NL"])
        lines.append("")
        # BOLD (Megan 2026-12-14, on the 3:10 post: "this is hard to read").
        # Slack bold; Raf's board only goes to Slack now (text_post
        # SLACK_INSTEAD), so no iMessage room shows the asterisks.
        lines.append("%s *Total Units: %d*" % (TROPHY, att_total + spec_total))
        lines.append("*AT&T Total: %d*" % att_total)
        lines.append("*Spectrum Total: %d*" % spec_total)
    if teams is not None:
        lines.extend(team_lines(counted, teams,
                                extra=[(e["team"], _spec_total(e)) for e in spec]))
    lines.extend(headcount_lines(stats))
    # NO GOAL LINE (Megan 2026-08-26, twice). There is no maintained source for
    # one. The brief's example said 80; the board has a cell literally labelled
    # "Goal" = 350, which is what I switched to -- and it is an annotation at
    # the bottom of a WEEK-HISTORY table whose newest row is WE 7/28-8/3, four
    # weeks stale, with an empty "New Goal" beside it where somebody meant to
    # replace it. Reading it by label was right; treating it as this week's
    # target was not. And the live post the field actually reads carries no goal
    # line at all. `goal` stays in the signature so wiring a real source back in
    # is one line -- but a number nobody recognises is worse than no number.
    if missing:
        who = ", ".join(short_name(i.get("sara_name", "?")) for i in missing)
        lines.append("")
        lines.append("%s %s sold with no row on this week's board - counted "
                     "above, not on the board yet." % (FIRE, who))
    return "\n".join(lines)


def headcount_lines(stats) -> List[str]:
    """The sales board's own headcount block, copied as it reads (Raf
    2026-10-21: "the data is on the sales board, just want it transported to
    the text chat all the time"). `stats` = fill.board_stats(); empty = no
    block. Only the first label is shortened -- "Total Reps in the Field /
    Board / Zero" is a column header, not a sentence."""
    if not stats:
        return []
    out = [""]
    for label, value in stats:
        if label.lower().startswith("total reps in the field"):
            label = "Total Reps in the Field"
        out.append("%s: %s" % (label, value or "-"))
    return out


def _spec_total(e: Dict) -> int:
    return sum(int(e.get(k, 0)) for k in ("Int", "TV", "NL"))


def _spectrum_line(e: Dict) -> str:
    """'Tori Whetsel 3 (Spectrum: 1 Int, 2 NL)'. A shared sale shows every
    name on it, as the room posted it: 'Chloe Smith / Ronnae 2 (...)'."""
    parts = ["%d %s" % (e[k], k) for k in ("Int", "TV", "NL") if e.get(k)]
    return "%s %d (Spectrum: %s)" % (e["name"], _spec_total(e), ", ".join(parts))


def team_lines(counted, teams, extra=()) -> List[str]:
    """One 'Team: n' line per team, highest first, under the TOTALS line.

    Every team on the board shows, a zero included -- a team missing from the
    list reads like a bug, a zero reads like a race. A rep the board can't
    place lands in Unassigned, which shows only when it has sales, so the team
    lines always add up to TOTALS.

    `extra` = (team, units) already placed by the caller -- Raf's Spectrum
    sales, whose team spectrum_slack.resolve found off the posted first
    name ('' = it couldn't, so Unassigned)."""
    from automations.weekly_knock_dispositions.teams import UNASSIGNED
    score = {t: 0 for t in teams.teams if t != UNASSIGNED}
    for rep, m in counted:
        t = teams.team_for(short_name(rep)) or teams.team_for(rep) or UNASSIGNED
        score[t] = score.get(t, 0) + rep_total(m)
    for t, n in extra or ():
        t = t or UNASSIGNED
        score[t] = score.get(t, 0) + int(n or 0)
    if not score.get(UNASSIGNED):
        score.pop(UNASSIGNED, None)
    order = sorted(score, key=lambda t: (t == UNASSIGNED, -score[t], t.lower()))
    # The leader gets the gold (Megan 2026-09-19). A tie at the top medals
    # every team in it; nobody medals at 0, and Unassigned never does.
    top = max([score[t] for t in score if t != UNASSIGNED] or [0])
    return [""] + ["%s: %d%s" % (t, score[t],
                                 " " + GOLD if top and score[t] == top
                                 and t != UNASSIGNED else "")
                   for t in order]


# --- delivery ---------------------------------------------------------------
def text_group(group: str, body: str, *, dry_run: bool = True, log=print) -> Dict:
    """One iMessage group. Resolved by NAME every time -- never a stored id.

    send_TEXT_to_group, not send_to_group: the latter is for the disposition
    posts where the image IS the content, and it deliberately refuses an
    image-less send ("a bare title would read as a broken send"). A leaderboard
    is pure text, so it wants the text-only twin -- which the first live send
    found out the hard way, 2026-08-26.
    """
    from automations.b2b_dispositions import text_post
    log("%s -> %s (%d chars)" % ("PREVIEW" if dry_run else "TEXT", group, len(body)))
    return text_post.send_text_to_group(group, body, dry_run=dry_run)


def slack(text: str, *, dry_run: bool = True, log=print) -> Optional[str]:
    """Post one line to #alphalete-sales. Returns the message ts (None on a
    dry run), so a follow-up can land in that post's thread."""
    log("%s -> #alphalete-sales: %s" % ("PREVIEW" if dry_run else "SLACK",
                                        text.replace("\n", " / ")[:120]))
    if dry_run:
        return None
    from automations.shared import slack_metrics_post as smp
    # SAME HELPER AS THE ICD POSTER, so the two cannot drift apart again --
    # batching reached one of them and not the other on 2026-09-18.
    fallback, blocks = _H.slack_blocks(text)
    kw = {"channel": C.SLACK_CHANNEL, "text": fallback}
    if blocks:
        kw["blocks"] = blocks
    try:
        resp = smp._client().chat_postMessage(**kw)
    except Exception:  # noqa: BLE001
        if not blocks:
            raise
        # A gif Slack cannot fetch rejects the whole post -- never let it cost
        # the sale line. Send it as it always went.
        resp = smp._client().chat_postMessage(channel=C.SLACK_CHANNEL, text=text)
    try:
        return str((resp or {}).get("ts") or "") or None
    except Exception:  # noqa: BLE001
        return None


def slack_reply(ts: str, text: str, *, dry_run: bool = True, log=print) -> None:
    """One line under an earlier post (the rep aside, see shared.rep_asides)."""
    log("%s -> #alphalete-sales (thread %s): %s"
        % ("PREVIEW" if dry_run else "SLACK", ts or "-", text))
    if dry_run or not ts:
        return
    from automations.shared import slack_metrics_post as smp
    smp._client().chat_postMessage(channel=C.SLACK_CHANNEL, text=text, thread_ts=ts)
