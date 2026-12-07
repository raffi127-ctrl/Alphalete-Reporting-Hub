"""Does a name printed on a document belong to the OBCL's person?

Used on an ID card (id_vision) and on a Sterling order ("Zabka, Airyana
Rakel", sterling_reports). Matched in code, never by a model's say-so:

  * surname: the OBCL's surname words are all on the document, or the
    document's are all on the OBCL (a two-surname card vs a one-surname OBCL:
    "ANTUNA HERNANDEZ" for Enriqueta Antuna, 12/7);
  * first name: one of the document's given names, the same first four
    letters, or a near-miss of the first given name (Cortney/Courtney).

Stdlib + digi_docs.namematch only: this ships to office computers.
"""
from __future__ import annotations

import difflib
from typing import List, Optional, Sequence


def _tokens(s: str) -> List[str]:
    from automations.digi_docs import namematch
    return [t for t in namematch.norm(s).replace("-", " ").split()
            if t not in namematch.SUFFIXES]


def name_fits(first: str, last: str, given: str, family: str) -> bool:
    g, f = _tokens(given), _tokens(family)
    lf, ll = _tokens(first), _tokens(last)
    if not (g and f and lf and ll):
        return False
    if not (set(ll) <= set(f) or set(f) <= set(ll)):
        return False
    want = lf[0]
    if want in g or any(len(want) >= 4 and t[:4] == want[:4] for t in g):
        return True
    return difflib.SequenceMatcher(None, want, g[0]).ratio() >= 0.80


def match(given: str, family: str, people: Sequence) -> Optional[object]:
    """The ONE person this document names, or None (nobody, or two fit)."""
    hits = [p for p in people if name_fits(p.first, p.last, given, family)]
    return hits[0] if len(hits) == 1 else None
