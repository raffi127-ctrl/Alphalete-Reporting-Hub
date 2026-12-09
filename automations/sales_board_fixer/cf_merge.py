"""Conditional-format rules split into many identical copies -> one rule each.

Until 2026-12-09 'cf_fragmented' was report-only (the "Late" rules: six copies
of "Late and 0 = red", six of "Late = purple"). Eve 2026-12-09: "ordenalo, no
tenés que dejar nada sin hacer, solo si no estás seguro de algo tenés que
avisármelo". So the copies become one rule -- but only when nothing on the board
can change color because of it:

  * a formula rule's references hang off the TOP-LEFT of its first range, so
    every copy must start at the same cell (otherwise the copies are not really
    the same rule, and merging would move what they look at);
  * order decides which color wins on a cell two rules both cover. For every
    cell, the order in which the distinct rules reach it must be the same
    before and after the merge. Any cell where that changes -> nothing merged,
    reported (Eve decides by DM, run._warn_unsure).

The merged rule takes the place of its FIRST copy (updateConditionalFormatRule
with every copy's ranges); the other copies are deleted, highest index first
(run.apply sorts the deletes). Skipped when another fixable rule finding on the
same tab would move the indices this run: it goes through the next morning.
"""
from __future__ import annotations

import json
import re
from typing import Dict, List, Tuple

from automations.sales_board_fixer import checks as K

KIND = "cf_merged"
K.KIND_LABEL.setdefault(KIND, "regla de formato condicional partida en copias: unida en una")
K.NOTE_LABEL.setdefault(KIND, "rule copies merged")

_IDX = re.compile(r"regla ([\d,]+)$")


def _anchor(rule: dict):
    rg = (rule.get("ranges") or [{}])[0]
    return rg.get("startRowIndex", 0), rg.get("startColumnIndex", 0)


def _formula(rule: dict) -> bool:
    cond = ((rule.get("booleanRule") or {}).get("condition") or {})
    return cond.get("type") == "CUSTOM_FORMULA" or "gradientRule" in rule


def _cells(rule: dict):
    for rg in rule.get("ranges") or []:
        for r in range(rg.get("startRowIndex", 0), rg.get("endRowIndex", 0)):
            for c in range(rg.get("startColumnIndex", 0), rg.get("endColumnIndex", 0)):
                yield r, c


def _order(rules: List[Tuple[str, dict]]) -> Dict[tuple, List[str]]:
    """{cell: [rule keys reaching it, first-come order, no repeats]}."""
    out: Dict[tuple, List[str]] = {}
    for key, rule in rules:
        for cell in _cells(rule):
            seq = out.setdefault(cell, [])
            if key not in seq:
                seq.append(key)
    return out


def plan(rules: List[dict], groups: List[List[int]]):
    """(merged {first index: new rule}, deleted indices, why not) for these
    groups of identical copies. why not = '' when the merge is safe."""
    keyed = [(json.dumps(K._rule_key(r), sort_keys=True, default=str), r) for r in rules]
    for g in groups:
        if any(_formula(rules[i]) for i in g) and len({_anchor(rules[i]) for i in g}) > 1:
            return {}, [], ("las copias de la regla %d empiezan en celdas distintas (su fórmula "
                            "mira otra cosa en cada una)" % g[0])
    merged: Dict[int, dict] = {}
    gone: List[int] = []
    for g in groups:
        ranges, seen = [], set()
        for i in g:
            for rg in rules[i].get("ranges") or []:
                k = json.dumps(rg, sort_keys=True)
                if k not in seen:
                    seen.add(k)
                    ranges.append(rg)
        merged[g[0]] = dict(rules[g[0]], ranges=ranges)
        gone += g[1:]
    after = [(keyed[i][0], merged.get(i, rules[i])) for i in range(len(rules)) if i not in gone]
    before, now = _order(keyed), _order(after)
    moved = [cell for cell, seq in before.items() if now.get(cell) != seq]
    if moved:
        r, c = moved[0]
        return {}, [], ("unirlas cambiaría qué color gana en %d celdas (ej. %s)"
                        % (len(moved), K.a1(r + 1, c + 1)))
    return merged, sorted(gone, reverse=True), ""


def fix(tab: str, sheet_id: int, rules: List[dict], found: List[K.Finding]) -> List[K.Finding]:
    """found with its 'cf_fragmented' findings turned into fixable merges --
    or left as they are (with the reason) when merging is not safe today."""
    frag = [x for x in found if x.kind == "cf_fragmented"]
    if not frag:
        return found
    busy = any(x.fixable and str(x.where).startswith("regla") for x in found
               if x.kind != "cf_fragmented")
    if busy:
        for x in frag:
            x.after = "1 regla (mañana: hoy se arreglan otras reglas de la misma tab)"
        return found
    groups = []
    for x in frag:
        m = _IDX.match(x.where or "")
        if m:
            groups.append([int(i) for i in m.group(1).split(",")])
    merged, gone, why = plan(rules, groups)
    if why:
        for x in frag:
            x.detail = "%s -- NO las uní: %s" % (x.detail, why)
        return found
    out = [x for x in found if x.kind != "cf_fragmented"]
    for g, x in zip(groups, frag):
        out.append(K.Finding(
            KIND, tab, x.where, "%s: %s" % (K.KIND_LABEL[KIND], K._rule_text(rules[g[0]])),
            before="%d copias" % len(g), after="1 regla",
            request={"updateConditionalFormatRule":
                     {"sheetId": sheet_id, "index": g[0], "rule": merged[g[0]]}}))
        for i in sorted(g[1:], reverse=True):
            out.append(K.Finding(
                KIND, tab, "regla %d" % i, "copia de la regla %d, borrada al unirlas" % g[0],
                before="copia", after="(borrada)",
                request={"deleteConditionalFormatRule": {"sheetId": sheet_id, "index": i}}))
    return out
