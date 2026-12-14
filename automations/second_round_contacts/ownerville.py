"""OwnerVille -> Onboard -> View Progress: a rep's Progress % (Carlos
2026-10-31: 100% = fully onboarded). One name at a time, through the table's
own search -- the table is server-side and only ever shows one page
(digi_docs.roster_check)."""
from __future__ import annotations

import re
from typing import Dict, Optional

PCT = re.compile(r"(\d{1,3})\s*%")
SEARCH_POLLS = 8          # x 500ms: how long one search waits for its row
# OwnerVille errors IN A ROW before the rest of the list is left for tomorrow
# (2026-12-02). On 12/1 OwnerVille stopped answering at ~7:30pm and all 213
# lookups of the 7pm cleanup timed out one by one: the run took 4 hours and
# held Lucy 1's one ownerville session the whole time, so Rep Knock Breakdown
# and Rep Knock Threads failed behind it. A name that is not checked is the
# same as a miss -- WAIT in rules.decide, never a removal -- so giving up
# early costs nothing but a day. A plain "not found" is NOT an error and does
# not count: only a lookup that raised does.
GIVE_UP_AFTER = 5


def _open_progress(page, campaign: str) -> None:
    from automations.b2b_dispositions.capture import capture_rqst
    from automations.headshots.ov_upload import (VIEW_PROGRESS_P, _campaign_select,
                                                  _show_all)
    rqst = capture_rqst(page)
    page.set_default_navigation_timeout(90000)
    page.goto("https://v2.ownerville.com/index.cfm?p=%s&rqst=%s" % (VIEW_PROGRESS_P, rqst),
              wait_until="domcontentloaded")
    try:
        page.wait_for_load_state("networkidle", timeout=60000)
    except Exception:  # noqa: BLE001
        pass
    _campaign_select(page).select_option(label=campaign)
    try:
        page.wait_for_load_state("networkidle", timeout=60000)
    except Exception:  # noqa: BLE001
        pass
    _show_all(page)


def _probes(name: str) -> list:
    """What to type in the table search: the last name, then the first name.

    NOT the 4-letter prefixes headshots also tries (2026-11-29). A row only
    counts here when it carries the WHOLE name (`pat` below), and any row with
    the whole name also matches the whole last/first name -- so a prefix search
    returns the same rows plus more, and can only find what the full word
    already found. Each probe that misses costs ~8s of waiting, and nearly
    every lookup misses all of them ('not found'), so the prefixes doubled
    the time: 80+ names took the audit past its 50-minute limit (11/29)."""
    parts = [p for p in name.split() if p]
    out, seen = [], set()
    for cand in ([parts[-1], parts[0]] if len(parts) > 1 else parts):
        c = cand.strip()
        if len(c) >= 3 and c.lower() not in seen:
            seen.add(c.lower())
            out.append(c)
    return out


def _visible_selects(page) -> list:
    """[(locator, selected text, [option texts])] for every visible select."""
    out = []
    sels = page.locator("select:visible")
    for i in range(sels.count()):
        s = sels.nth(i)
        try:
            opts = [o.strip() for o in s.locator("option").all_inner_texts()]
            cur = s.evaluate("e => e.selectedIndex >= 0 ? e.options[e.selectedIndex].text : ''")
        except Exception:  # noqa: BLE001
            continue
        out.append((s, (cur or "").strip(), opts))
    return out


def _owner_switch(page):
    from automations.headshots.ov_upload import _OWNER_OPTION
    for s, cur, opts in _visible_selects(page):
        if opts and sum(1 for o in opts if _OWNER_OPTION.search(o)) * 2 > len(opts):
            return s, cur, opts
    return None, "", []


INSIDE = object()    # probe target: the owner's own office, via Office Access


def probe(names_by_owner: Dict[str, list], log=print) -> None:
    """READ-ONLY (Eve 2026-12-07): which OwnerVille owner + campaign holds the
    people an office DID start. The 2nd-round audit looks everyone up on
    RES-AT&T in whatever owner the session lands on, and for Omar, Vincent and
    Hasan it found none of their own starters there. For each owner: switch
    the owner switcher to them, then search their starters on every campaign.
    The switcher is put back where it was at the end."""
    from automations.digi_docs import ownerville as ov
    from automations.headshots.ov_upload import _campaign_select, _show_all, _wait_loaded
    with ov.session(headless=True, verbose=False) as page:
        _open_progress(page, "RES-AT&T")
        for s, cur, opts in _visible_selects(page):
            log("select: now %r, %d options" % (cur, len(opts)))
        sw, start, owners = _owner_switch(page)
        log("owner switcher: %s" % ("now %r" % start if sw else "NOT on this page"))
        campaigns = [o for o in _campaign_select(page).locator("option").all_inner_texts() if o.strip()]
        log("campaigns: %s" % " | ".join(c.strip() for c in campaigns))
        try:
            for owner, names in names_by_owner.items():
                last = owner.split()[-1].lower()
                hits = [o for o in owners if last in o.lower()]
                log("== %s: switcher options %s" % (owner, hits or "NONE"))
                targets = [None] + hits[:2]          # as-is first, then their own
                # NO SWITCHER ANY MORE (2026-12-13): OwnerVille took the owner
                # switcher off View Progress, so "their own" office is reached
                # the way --release-brake reaches it -- Office Access -> View.
                # Without this the probe only ever read the home office, and
                # for Algemar that answered nothing.
                if not hits and not sw:
                    targets.append(INSIDE)
                for tgt in targets:
                    label = "inside" if tgt is INSIDE else (tgt or "as-is")
                    if tgt is INSIDE:
                        here = []
                        try:
                            if _enter_office(page, owner, log=log):
                                _open_progress(page, "RES-AT&T" if "RES-AT&T" in
                                               [c.strip() for c in campaigns] else campaigns[0].strip())
                                here = [o for o in _campaign_select(page).locator("option")
                                        .all_inner_texts() if o.strip()]
                        except Exception as e:  # noqa: BLE001
                            log("   [inside] could not open their View Progress (%s)" % type(e).__name__)
                        log("   [inside] campaigns: %s" % (" | ".join(c.strip() for c in here) or "NONE"))
                    elif tgt:
                        sw2, _, _ = _owner_switch(page)
                        sw2.select_option(label=tgt)
                        _wait_loaded(page)
                    for camp in (here if tgt is INSIDE else campaigns):
                        camp = camp.strip()
                        try:
                            # A FRESH PAGE PER CAMPAIGN: switching on the page
                            # already open timed out on its second campaign
                            # (12/13, RES-AT&T after Charter). _open_progress
                            # navigates, selects and shows all, as the audit does.
                            _open_progress(page, camp)
                        except Exception as e:  # noqa: BLE001
                            log("   [%s / %s] campaign switch failed (%s)" % (label, camp, type(e).__name__))
                            continue
                        found = []
                        for n in names:
                            try:
                                p = progress_for(page, n)
                            except Exception as e:  # noqa: BLE001
                                p = "ERR %s" % type(e).__name__
                            if p is not None:
                                found.append("%s=%s" % (n, p))
                        log("   [%s / %s] %d of %d found %s"
                            % (label, camp, len(found), len(names), found))
                    if tgt is INSIDE:
                        try:
                            from automations.focus_office_att.run_all_owners import _exit_impersonation
                            _exit_impersonation(page)
                        except Exception:  # noqa: BLE001
                            pass
        finally:
            if sw and start:
                try:
                    sw3, _, _ = _owner_switch(page)
                    sw3.select_option(label=start)
                    _wait_loaded(page)
                    log("owner switcher put back to %r" % start)
                except Exception as e:  # noqa: BLE001
                    log("COULD NOT put the owner switcher back to %r (%s)" % (start, type(e).__name__))


def progress_for(page, name: str) -> Optional[int]:
    """The Progress % on the (single) row carrying this whole name, or None
    when the row is missing, ambiguous, or has no percentage."""
    from automations.headshots.ov_upload import _search_box
    parts = [p for p in name.split() if p]
    if not parts:
        return None
    pat = re.compile(r"\s+".join(re.escape(p) for p in parts), re.I)
    for probe in _probes(name):
        box = _search_box(page)
        box.fill("")
        box.press_sequentially(probe, delay=40)
        rows = None
        # 4s per search, not 8 (2026-11-29). Nearly every lookup is a miss
        # (~140 of ~155 on 11/29), and a miss waits out the whole window, so
        # this window IS the audit's run time: 49 of its 50 minutes that day.
        # A slow-OwnerVille miss is safe -- no percentage means WAIT in
        # rules.decide, never a removal -- it just checks again tomorrow.
        for _ in range(SEARCH_POLLS):
            page.wait_for_timeout(500)
            rows = page.locator("tbody tr").filter(has_text=pat)
            if rows.count():
                page.wait_for_timeout(800)
                rows = page.locator("tbody tr").filter(has_text=pat)
                break
        if rows is None or rows.count() != 1:
            continue
        cells = [c.strip() for c in rows.first.locator("td").all_inner_texts()]
        for c in reversed(cells):           # Progress is the far-right column
            m = PCT.search(c)
            if m:
                return int(m.group(1))
        return None
    return None


def _enter_office(page, owner: str, log=print) -> bool:
    """Office Access -> "View" on `owner`'s office (impersonation), checked.
    False (and logged) when it can't be done -- the caller then has no answer
    for that owner's names, which is never a removal."""
    from automations.focus_office_att.aliases import alias_to_canonical, load_aliases
    from automations.focus_office_att.run_all_owners import (
        _navigate_to_office_access, _find_owner_and_impersonate, _exit_impersonation)
    from automations.rashad_metrics.knocks_pull import assert_impersonating
    aliases = load_aliases()
    canonical = alias_to_canonical(owner, aliases)
    _exit_impersonation(page)
    if not _navigate_to_office_access(page):
        log("  %s: Office Access did not load -- not looked up" % owner)
        return False
    rqst, why = _find_owner_and_impersonate(page, canonical, aliases)
    if not rqst:
        log("  %s: couldn't open their office in OwnerVille (%s) -- not looked up" % (owner, why))
        return False
    assert_impersonating(page, rqst, canonical, aliases, verbose=False)
    log("  %s: inside their own office in OwnerVille" % owner)
    return True


def progress_many(names_by_campaign: Dict[str, list], log=print,
                  give_up_after: int = GIVE_UP_AFTER,
                  errors: Optional[set] = None,
                  inside: Optional[Dict[str, tuple]] = None) -> Dict[str, Optional[int]]:
    """{name: progress%} for every (campaign -> [names]) in ONE OwnerVille session.

    Stops after `give_up_after` lookups in a row raise: the names it never
    got to are left out of the result, which every caller reads as None.
    `errors`, when given, collects the names whose lookup RAISED -- the one
    caller that has to tell "not in OwnerVille" from "could not ask"
    (run_audit --release-brake) reads it."""
    from automations.digi_docs import ownerville as ov
    out: Dict[str, Optional[int]] = {}
    total = sum(len(v) for v in names_by_campaign.values())
    in_a_row = 0
    with ov.session(headless=True, verbose=False) as page:
        for campaign, names in names_by_campaign.items():
            if not names:
                continue
            _open_progress(page, campaign)
            for n in names:
                try:
                    out[n] = progress_for(page, n)
                    in_a_row = 0
                except Exception as e:  # noqa: BLE001
                    log("  %s: OwnerVille read failed (%s)" % (n, type(e).__name__))
                    out[n] = None
                    if errors is not None:
                        errors.add(n)
                    in_a_row += 1
                log("  View Progress %s: %s -> %s" % (campaign, n, "%s%%" % out[n] if out[n] is not None else "not found"))
                if in_a_row >= give_up_after:
                    log("  OwnerVille stopped answering (%d lookups in a row failed) -- the other %d "
                        "wait for tomorrow's check; nobody is removed for it"
                        % (in_a_row, total - len(out)))
                    return out
        # `inside`: {owner: (campaign, names)} looked up INSIDE that owner's own
        # office (2026-12-07, --release-brake). A name never reached is left
        # out of `out` AND put in `errors`, so it is kept, not removed.
        for owner, (campaign, names) in (inside or {}).items():
            if not names:
                continue
            try:
                ok = _enter_office(page, owner, log=log)
            except Exception as e:  # noqa: BLE001
                log("  %s: opening their office failed (%s: %s)" % (owner, type(e).__name__, str(e)[:120]))
                ok = False
            if ok:
                try:
                    _open_progress(page, campaign)
                except Exception as e:  # noqa: BLE001
                    log("  %s: View Progress didn't open (%s)" % (owner, type(e).__name__))
                    ok = False
            if not ok:
                # NO OFFICE OF THEIR OWN TO OPEN (2026-12-14): Kareem is a new
                # owner training in Raf's office and OwnerVille has no office
                # under his name, so none of his names were ever asked and his
                # release refused. They are asked at home instead
                # (_home_second_look, right below); a name it can't re-check
                # there still goes in `errors` and is kept, and the release's
                # control -- his own starters, found somewhere -- still has to pass.
                log("  %s: asking at home instead" % owner)
                for n in names:
                    out.setdefault(n, None)
                continue
            misses = 0
            for n in names:
                try:
                    out[n] = progress_for(page, n)
                    misses = 0
                except Exception as e:  # noqa: BLE001
                    log("  %s: OwnerVille read failed (%s)" % (n, type(e).__name__))
                    out[n] = None
                    if errors is not None:
                        errors.add(n)
                    misses += 1
                log("  View Progress [%s] %s: %s -> %s" % (owner, campaign, n,
                    "%s%%" % out[n] if out[n] is not None else "not found"))
                if misses >= give_up_after:
                    rest = [x for x in names if x not in out]
                    if errors is not None:
                        errors.update(rest)
                    log("  %s: OwnerVille stopped answering -- %d not looked up, all kept" % (owner, len(rest)))
                    break
        if inside:
            try:
                from automations.focus_office_att.run_all_owners import _exit_impersonation
                _exit_impersonation(page)
            except Exception:  # noqa: BLE001
                pass
            _home_second_look(page, inside, out, errors, log, give_up_after)
    return out


def _home_second_look(page, inside, out, errors, log, give_up_after) -> None:
    """AND AT HOME (2026-12-13). Some offices onboard their new starts under the
    session's OWN office, not their own: the 12/13 probe found 2 of 6 of
    Algemar's starters at home on RES-AT&T (81%) and 0 of 6 inside his office,
    so his release refused ("OwnerVille found none of the 16 people this office
    started"). Every name the inside lookup did NOT find is asked again at home;
    a name OwnerVille knows in either place is kept. A name this pass cannot
    re-check goes in `errors`, which the release reads as "not checked" -- kept."""
    for owner, (campaign, names) in inside.items():
        again = [n for n in dict.fromkeys(names)
                 if n in out and out[n] is None and not (errors is not None and n in errors)]
        if not again:
            continue
        try:
            _open_progress(page, campaign)
        except Exception as e:  # noqa: BLE001
            log("  %s: home View Progress didn't open (%s) -- %d kept, not re-checked"
                % (owner, type(e).__name__, len(again)))
            if errors is not None:
                errors.update(again)
            continue
        misses = 0
        for i, n in enumerate(again):
            try:
                p = progress_for(page, n)
                misses = 0
            except Exception as e:  # noqa: BLE001
                log("  %s: OwnerVille read failed (%s)" % (n, type(e).__name__))
                p = None
                if errors is not None:
                    errors.add(n)
                misses += 1
            if p is not None:
                out[n] = p
            log("  View Progress [home, for %s] %s: %s -> %s" % (owner, campaign, n,
                "%s%%" % p if p is not None else "not found"))
            if misses >= give_up_after:
                rest = again[i + 1:]
                if errors is not None:
                    errors.update(rest)
                log("  %s: OwnerVille stopped answering at home -- %d not re-checked, all kept"
                    % (owner, len(rest)))
                break
