"""Wednesday: who leads each new start -- trainer, their upline, team leader.

RAF'S ASK (Slack, 2026-12-11): "Can we have Lucy check who the trainer is on
Wednesday morning and add the upline as well as the upline team leader? Maybe
we could base it off the mind map that it makes? The leaders definitely get a
little upset that they're never in the upline chat. They want to be the
upline." Eve: name them in the chat as the new start's leaders.

ONE TREE, THE MIND MAP'S. The map hangs everyone off their trainer ("their
trainer is their upline", Megan 2026-09-20) and puts a leader on each team's
roof. This module builds that SAME tree with the map's own functions
(sales_board_mind_map.run) -- never a second reading of the board -- and asks
it three questions about the trainer the New Starts box names on Wednesday:

  * TRAINER      -- the box's Trainers cell (Raf: "check who the trainer is on
                    Wednesday morning"), shown as the map spells the person.
  * UPLINE       -- the trainer's own trainer: their parent on the map.
  * TEAM LEADER  -- the name on the roof of the trainer's team (plan_teams).
                    Alphaletes runs on several lines and has no roof name; then
                    only the team is named.

The same person never shows twice (a trainer whose upline IS the team leader
gets two lines, not three). A trainer the map can't place is still named as
the trainer -- with no upline / leader invented for them.

Read-only. Python 3.9-safe.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from automations.upline_chat import config as C


@dataclass
class Leaders:
    trainer: str = ""        # as the map spells them ('' = no trainer yet)
    upline: str = ""         # '' when none, or the same as trainer / leader
    team_leader: str = ""
    team: str = ""
    why: str = ""            # why the map couldn't place the trainer, if so

    @property
    def empty(self) -> bool:
        return not self.trainer

    def lines(self) -> List[str]:
        out = []
        if self.trainer:
            out.append("Trainer: %s" % self.trainer)
        if self.upline:
            out.append("Upline: %s" % self.upline)
        if self.team_leader:
            out.append("Team leader: %s%s" % (
                self.team_leader, " (%s)" % self.team if self.team else ""))
        elif self.team:
            out.append("Team: %s" % self.team)
        return out


def message(first: str, ld: Leaders) -> str:
    return C.LEADERS_MSG.format(first=first, lines="\n".join(ld.lines()))


class MapTree:
    """The mind map's tree for this week, plus the lookups we need."""

    def __init__(self, roots, groups):
        from automations.sales_board_mind_map import run as MM
        self.MM = MM
        self.nodes: Dict[str, object] = {}
        for root in roots:
            for r in root.subtree():
                if not r.terminated:
                    self.nodes.setdefault(MM._base(r.name), r)
        # team name -> its roof name ('' for Alphaletes and the like)
        self.lead_of: Dict[str, str] = {g[0]: g[3] for g in groups}

    def find(self, raw: str):
        return self.MM._resolve(raw, self.nodes)

    def team_of(self, node) -> str:
        return self.MM.branch_team(node.upline)

    def leaders_for(self, trainer_cell: str) -> Leaders:
        MM = self.MM
        raw = (trainer_cell or "").strip()
        if not raw:
            return Leaders(why="no trainer in the New Starts box yet")
        if MM._base(raw) in MM.OFFICE_TRAINERS:
            # Trained by the office itself: Raf & JD are already in the chat.
            return Leaders(trainer=" ".join(raw.split()))
        node = self.find(raw)
        if node is None:
            return Leaders(trainer=" ".join(raw.split()),
                           why="the mind map has nobody called %r" % raw)
        trainer = node.display
        parent = getattr(node, "_parent", None)
        upline = parent.display if parent is not None else ""
        team = self.team_of(node)
        if team in ("No team", MM.NO_TRAINER):
            team = ""
        lead = self.lead_of.get(team, "") if team else ""
        if upline and upline in (trainer, lead):
            upline = ""
        if lead == trainer:
            lead = ""         # they ARE the team leader: 'Trainer' says it
        return Leaders(trainer=trainer, upline=upline, team_leader=lead,
                       team=team)


def load_tree(today: dt.date, log=print) -> Tuple[str, MapTree]:
    """(sales board tab, the map's tree) -- the same steps the map's own main()
    takes, so the chat and the 6am map never disagree about who leads whom."""
    from automations.sales_board_mind_map import run as MM
    title, reps, _palette, gone = MM.read_board(today, logfn=log)
    live = {MM._base(r.name): r for r in reps if not r.terminated}
    wanted = {MM._base(t) for t in [r.trainer for r in reps]
              if MM._base(t) and MM._base(t) not in MM.OFFICE_TRAINERS
              and MM._resolve(t, live) is None}
    departed = dict(gone)
    still = {w for w in wanted if w not in departed}
    if still:
        departed.update(MM.lookback_trainers(MM.BD.open_by_key(MM.SHEET_ID),
                                             today, still, tab=title))
    roots = MM.build_tree(reps, departed=departed, logfn=lambda *_: None)
    groups = MM.plan_teams(roots, list(reps))
    return title, MapTree(roots, groups)
