"""Materialize onboarding submissions into the report wiring.

The form (app.py) writes each office's config to the 'Office Onboarding' tab —
the source of truth. This step reads that tab and turns it into the two things a
new office actually needs to run:

  1. a row in the family registry  (office_metrics or b2b_metrics), written to a
     COMMITTED `onboarded_offices.json` that offices.py merges at import — so the
     Hub card, the runner, and Pay Structure all pick the office up with no
     hand-editing (they already read OFFICES).
  2. a `<key>_metrics` entry in day_orchestrator/schedule_config.json, assigned
     to the machine the office's view owners imply (Lucy 1 / Lucy 2).

DRY-RUN by default — prints exactly what would change and runs the family's own
validate() so a duplicate channel/view/key is refused BEFORE anything is written.
`--write` applies it. Nothing is committed or pushed here; Megan reviews the git
diff and commits (repo is public — see CLAUDE.md).

  python -m automations.office_onboarding.apply              # show the plan
  python -m automations.office_onboarding.apply --write      # write JSON + schedule
  python -m automations.office_onboarding.apply --only cyrus # one office
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

from automations.office_onboarding import store
from automations.office_onboarding.schema import (
    OnboardingRecord, REPORTS_BY_KEY, validate)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEDULE_CONFIG = REPO_ROOT / "automations" / "day_orchestrator" / "schedule_config.json"
ICD_MAPPINGS = (REPO_ROOT / "automations" / "recruiting_report"
                / "icd_office_mappings.json")
# --- Offboarded offices ------------------------------------------------------
# An office that has been TURNED OFF on purpose. `plan()` reads the 'Office
# Onboarding' tab and this module only ever MERGES what it finds there
# (_merge_json / _patch_schedule / _patch_icd_mappings all add-or-update, none of
# them delete), so removing an office from the registries is not durable on its
# own: while its row is still on that tab, the next `apply --write` puts it
# straight back and the alerts resume.
#
# drew (Precision Management) is the case that proved it. Megan asked three
# times to have Drew removed. He came out of both registries and the schedule on
# 8/23 (commit fcb0145), and that commit's own note flagged this exact hole —
# the tab still holds his row, and taking it off the tab is Megan's call because
# it's her data (CLAUDE.md: never touch user data without confirming).
#
# So the denylist lives in CODE, where an offboard survives the next apply
# without anybody editing a spreadsheet. Same pattern
# weekly_knock_dispositions.offices already uses (_EXCLUDED_KEYS).
#
# TO RE-ENROLL an office: delete its line here. Its row on the tab is untouched,
# so the next `apply --write` wires it back up exactly as before.
# drew WAS here 2026-08-23 ("Precision Management moved to another Slack
# workspace; every post to C0A7871FAUV failed and alerted daily -- 'remove
# drew', asked three times") and came OFF 2026-09-28: he is back, in a new
# private channel, C0C4YKN7QGJ, with Lucy a member (Megan: "reactivate his
# metrics and trackers to post in this channel"). His registry entries were
# re-added by hand, not through the tab.
OFFBOARDED_KEYS: Dict[str, str] = {}


def _drop_offboarded(plans: List[dict]) -> tuple:
    """(kept, dropped) — split a plan list on the offboard denylist.

    Applied BEFORE --only, so `apply --only drew` can't resurrect an office
    either. Dropped offices are printed, never skipped silently: a submission
    that quietly vanishes is its own kind of bug report."""
    kept, dropped = [], []
    for p in plans:
        key = getattr(p.get("rec"), "key", None)
        (dropped if key in OFFBOARDED_KEYS else kept).append(p)
    return kept, dropped


ONBOARDED_JSON = {
    "d2d": REPO_ROOT / "automations" / "office_metrics" / "onboarded_offices.json",
    "b2b": REPO_ROOT / "automations" / "b2b_metrics" / "onboarded_offices.json",
}


def _office_row(rec: OnboardingRecord) -> dict:
    """The registry row for this office, in the family's Office(...) field shape.
    Per-office view URLs are included only when the office enrolled a real one
    (shared-view reports leave them empty, matching the pure-config offices)."""
    views = {er.key: er.view_url.strip()
             for er in rec.enrolled_views()}
    row = {
        "key": rec.key,
        "report_id": rec.report_id(),
        "label": rec.display_label(),
        "owner": rec.owner,
        "channel_id": rec.channel_id,
        "channel_name": rec.channel_name,
        "sheet_id": rec.sheet_id,
        "knocks_office": rec.knocks_office,
        "ov_account": rec.ov_account,
        "owner_office": rec.owner_office,   # B2B "Owner & Office" slice value
        "business_name": rec.business_name,
        "website": rec.website,
        "header_label": rec.header_label,
        "thresholds": rec.thresholds,   # universal house standard (not per-office)
        "enrolled_reports": [er.key for er in rec.ordered_reports()],  # thread order
        "report_order": {er.key: er.order for er in rec.ordered_reports()},
        "per_office_views": views,      # {report_key: url} — usually empty
        "machine": rec.machine(),
        "campaign": rec.campaign,       # fiber_d2d | nds_d2d | b2b_att | b2b_box
        "notes": rec.notes,
    }
    # Delivery by email (no Slack). Written only when the office actually has
    # addresses, so every existing row stays byte-identical.
    if rec.emails_only():
        row["email_to"] = [a.strip() for a in rec.email_to if (a or "").strip()]
    # Per-channel fan-out plans (channel + its metric subset). The runner only
    # fans out when EVERY plan carries a resolved channel_id (set on finalize);
    # otherwise it posts everything to the primary channel. Carry them through so
    # the office_metrics/b2b_metrics merge can enable the fan-out.
    if rec.channel_plans:
        row["channel_plans"] = [
            {"channel_id": p.channel_id, "channel_name": p.channel_name,
             "report_keys": list(p.report_keys), "header_label": ""}
            for p in rec.channel_plans]
    # D2D offices are set up by DUPLICATING the "Master Metrics Templates"
    # workbook (Megan 2026-07-28), whose churn/ABP tabs are named on the
    # "Lucy ..." convention — not the older "Local Office - ..." names the fills
    # default to. Carry those labels so the runner writes to the tabs that
    # actually exist (office_metrics.runner passes them as CHURN_NI_TAB /
    # CHURN_WL_TAB / ABP_TAB). B2B has its own tab handling, so scope to D2D.
    if rec.family == "d2d":
        row["churn_ni_tab"] = "Lucy New INT Churn"
        row["churn_wl_tab"] = "Lucy Wireless Churn"
        row["abp_tab"] = "Lucy New INT ABP%"
    return row


def _destination(rec: OnboardingRecord) -> str:
    """Where this office's day lands, for anything that DISPLAYS it (the Hub card
    name, the schedule note). A channel for almost everyone; an inbox for an
    office whose owner has no Slack — and the label has to say so, or the card
    reads as an office with no destination at all."""
    if rec.emails_only():
        return "email: " + ", ".join(a.strip() for a in rec.email_to if a.strip())
    return rec.channel_name


def _schedule_entry(rec: OnboardingRecord, order_hint: float) -> dict:
    """A schedule_config.json report entry mirroring cyrus_metrics: runs the
    family runner for this office, machine-assigned, P1 daily, manifest-verified."""
    entry = {
        "order": order_hint,
        "on_scheduler": True,
        "display_name": f"{rec.display_label().split(chr(39))[0]}'s "
                        f"{'B2B' if rec.family == 'b2b' else 'Daily'} Metrics "
                        f"({_destination(rec)})",
        "source_type": "tableau",
        "data_sources": ["tableau:order_log"],
        "command": [rec.runner_module()],
        # The post flag differs per runner: office_metrics (D2D) uses --live,
        # b2b_metrics uses --post. A hardcoded --live made every B2B office's
        # schedule entry crash ("unrecognized arguments: --live"), 2026-07-31.
        "base_args": ["--office", rec.key,
                      "--post" if rec.family == "b2b" else "--live"],
        "cadence": {"weekdays": [0, 1, 2, 3, 4, 5, 6]},
        "priority": "P1",
        "freshness_target": None,
        "depends_on": [],
        "timeout_minutes": 60,
        "verify": {"type": "manifest", "report_id": rec.report_id()},
        "_note": (f"Office metrics for {rec.key} -> {_destination(rec)}. "
                  f"Onboarded via office_onboarding on {rec.submitted_at or '?'}. "
                  f"Machine {rec.machine()} (view owners)."),
        "_onboarded": True,
    }
    # ALWAYS name the machine (lucy-cleanup 6.2, 2026-12-01). Leaving it out
    # meant Lucy 1 by default, and Lucy 1 is the overloaded box. Carlos's
    # (Lucy 2) family keeps its box; a D2D office goes to the metrics box for
    # its time zone, picked in office_metrics/offices.py.
    if rec.machine() == "Lucy 2":
        entry["machine"] = "Lucy 2"
    else:
        from automations.office_metrics import offices as _off
        tz = _off.OFFICE_TIMEZONES.get(rec.key, _off.DEFAULT_TIMEZONE)
        nds = "nds" in (getattr(rec, "campaign", "") or "").lower()
        entry["machine"] = _off.metrics_box_for(tz, nds=nds)
        entry["_note"] = entry["_note"].replace(
            "Machine {} (view owners).".format(rec.machine()),
            "Machine {} (metrics box for {}).".format(entry["machine"], tz))
    return entry


def plan() -> List[dict]:
    """Build per-office plans from the stored submissions."""
    out = []
    for d in store.load_all():
        rec = store.record_from_json(d)
        reg = store.existing_registry(exclude_key=rec.key)
        problems = validate(
            rec, existing_channels=reg["channels"],
            existing_keys=[k for k in reg["keys"] if k != rec.key],
            existing_views=reg["views"])
        out.append({"rec": rec, "problems": problems,
                    "row": _office_row(rec),
                    "family": rec.family})
    return out


# Fields whose value must keep Tableau's `NAME [office]` shape across a
# regeneration. Only the one field the slice actually rides on.
_TABLEAU_SHAPED_FIELDS = ("owner_office",)


def _loses_tableau_shape(field: str, value, prior) -> bool:
    """True when a regenerated `field` would replace a Tableau-shaped stored
    value with one that cannot match Tableau at all.

    Only `owner_office` is judged, and only on SHAPE — Tableau's "Owner &
    Office" values are `NAME [office]`, the same one-line test
    `b2b_metrics.runner._slice_is_plausible` applies at run time. A value with
    no bracket is one nothing can ever match, so it is never an improvement on
    one that has them. Everything else merges exactly as before.

    Deliberately not "is the stored value right" — that needs Tableau. This
    only refuses to trade a matchable value for an unmatchable one.
    """
    if field not in _TABLEAU_SHAPED_FIELDS:
        return False
    new, old = str(value or "").strip(), str(prior or "").strip()
    if not new or not old:
        return False                      # the empty-value guard owns that case
    shaped = lambda s: "[" in s and "]" in s      # noqa: E731
    return shaped(old) and not shaped(new)


def _merge_json(path: Path, rows: List[dict], write: bool) -> str:
    """Merge office rows into a family's onboarded_offices.json (keyed by 'key',
    last write wins). Returns a short human summary.

    A MERGE, NOT A REPLACEMENT (2026-09-05). This said "merge" and did
    `existing[key] = row` — a whole-record overwrite that silently threw away
    every field the onboarding FORM has no column for. `per_office_views` is
    that field: the form only carries a view URL when an office enrolled a real
    one, so `_office_row` regenerates it as `{}` for everyone else, and an
    overwrite turns a hand-authored override into an empty dict.

    That is what re-broke Jamis's B2B churn. On 2026-09-04 his three churn
    sections were pointed at ALLTEAMWireless (c10f46e) because the shared team
    view returns nothing for his Owner & Office; Sabrina got the same three plus
    a corrected `owner_office`. At 17:30 that evening an unrelated enrollment
    ran `apply` and the auto-commit ("enrollments: auto-commit confirmed
    offices", 305719c) reset both offices to `per_office_views: {}` — and the
    next morning b2b_metrics dropped `jamis: churn_wireless / churn_int /
    churn_air` again, exactly as before the fix. Nothing in the commit or the
    channel said a fix had been reverted; it read as the bug coming back.

    So: shallow-merge over the existing record, and never let a regenerated
    EMPTY value ("" / {} / []) blank a non-empty one that is already there. The
    form still wins whenever it actually has something to say — a renamed
    channel, a new report, a changed sheet id all still apply. This mirrors what
    the two sibling patchers in this file already do: `_patch_schedule` merges
    (`{**reports.get(rid, {}), **entry}`) and preserves a tuned `order`, and
    `_patch_icd_mappings` "never overwrites an existing alias". This was the
    outlier.

    `owner_office` NOW HOLDS ITS SHAPE TOO (2026-09-14). The paragraph that
    used to sit here said this "deliberately does NOT solve" a WRONG non-empty
    value overwriting a hand-corrected one, naming Sabrina: the form submitted
    "Sabrina Alicea Alisei Inc.", Tableau wants "SABRINA ALICEA [alisei, inc.]",
    and the correction "needs re-correcting after a submission". Nobody
    re-corrected it. The bad value sat in the committed JSON from 2026-09-04
    until 2026-09-14 and only surfaced because `test_no_data_yet` started
    failing on it — ten days in which `_slice_is_plausible` called every one of
    her Owner & Office sections a misconfiguration, which is exactly right and
    exactly what no one was reading.

    "It needs a human to redo it every time" is not a fix, so the same rule the
    empty-value guard uses now covers this one field: Tableau's Owner & Office
    values are `NAME [office]`, so a regenerated value with NO bracket must
    never replace a stored one that HAS them. The form still wins whenever it
    submits something shaped like a real Tableau value — a genuine rename, a
    new office — because then both carry brackets and the guard doesn't engage.
    Refusals are RETURNED in the summary rather than swallowed, so the person
    running `apply` sees that the form disagrees with the file and which value
    won. The durable fix is still to capture the Tableau spelling on the form
    itself; this stops the gap from silently costing days in the meantime."""
    existing: Dict[str, dict] = {}
    if path.exists():
        try:
            existing = {r["key"]: r for r in json.loads(path.read_text())}
        except Exception:
            existing = {}
    added = [r["key"] for r in rows if r["key"] not in existing]
    updated = [r["key"] for r in rows if r["key"] in existing]
    kept: List[str] = []
    for r in rows:
        prior = existing.get(r["key"])
        if not prior:
            existing[r["key"]] = r
            continue
        merged = {**prior, **r}
        for field, value in r.items():
            # An empty regenerated value means the FORM had nothing to say about
            # this field, not that the office wants it cleared.
            if not value and prior.get(field):
                merged[field] = prior[field]
            elif _loses_tableau_shape(field, value, prior.get(field)):
                merged[field] = prior[field]
                kept.append("{}.{}".format(r["key"], field))
        existing[r["key"]] = merged
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(list(existing.values()), indent=2))
        tmp.replace(path)
    summary = f"{path.relative_to(REPO_ROOT)}: +{added or '—'} ~{updated or '—'}"
    if kept:
        # SAY IT. A silent refusal is how the last one cost ten days: the form
        # and the file disagree, and the person running `apply` is the only one
        # who can go correct the form.
        summary += (" · KEPT the stored value over the form's for {} "
                    "(the form's has no 'NAME [office]' brackets — fix it on "
                    "the Office Onboarding tab)".format(", ".join(kept)))
    return summary


def _patch_schedule(entries: Dict[str, dict], write: bool) -> str:
    raw = json.loads(SCHEDULE_CONFIG.read_text())
    reports = raw.setdefault("reports", {})
    added, updated = [], []
    for rid, entry in entries.items():
        (updated if rid in reports else added).append(rid)
        # preserve an existing explicit order if one was already tuned
        if rid in reports and reports[rid].get("order") is not None:
            entry["order"] = reports[rid]["order"]
        reports[rid] = {**reports.get(rid, {}), **entry}
    if write:
        tmp = SCHEDULE_CONFIG.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(raw, indent=2))
        tmp.replace(SCHEDULE_CONFIG)
    return f"schedule_config.json: +{added or '—'} ~{updated or '—'}"


def _patch_icd_mappings(plans: "List[dict]", write: bool) -> str:
    """Pin each onboarded owner → OwnerVille account number in the COMMITTED
    icd_office_mappings.json — the FIRST stop of the knocks/Time Gaps office
    resolution — so a new office works day one instead of needing a hand
    alias (drew's 22583, commit a50426c). Never overwrites an existing
    DIFFERENT pin (that's a human call); reports it instead."""
    try:
        base = json.loads(ICD_MAPPINGS.read_text())
    except Exception:                                # noqa: BLE001
        base = {}
    added: List[str] = []
    conflicts: List[str] = []
    for p in plans:
        rec = p["rec"]
        acct = (rec.ov_account or "").strip()
        if not acct or not acct.isdigit():
            continue
        for nm in {rec.owner.strip().lower(),
                   (rec.knocks_office or "").strip().lower()}:
            if not nm:
                continue
            cur = base.get(nm)
            if cur is None:
                base[nm] = acct
                added.append(f"{nm} -> {acct}")
            elif str(cur) != acct:
                conflicts.append(f"{nm}: keeps {cur} (form said {acct})")
    if write and added:
        tmp = ICD_MAPPINGS.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(dict(sorted(base.items())), indent=2) + "\n")
        tmp.replace(ICD_MAPPINGS)
    out = f"icd_office_mappings.json: +{added or '—'}"
    if conflicts:
        out += "  ⚠️ " + "; ".join(conflicts)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="office_onboarding.apply")
    ap.add_argument("--write", action="store_true",
                    help="apply the changes (default: dry-run / show plan).")
    ap.add_argument("--only", default=None, help="materialize a single office key.")
    ap.add_argument("--registry-only", action="store_true",
                    help="write ONLY the onboarded_offices.json registries — "
                         "never schedule_config.json. Used by the enrollment "
                         "auto-commit (the schedule file is hot on the "
                         "runners; committing it from elsewhere makes "
                         "conflicts).")
    args = ap.parse_args(argv)

    plans = plan()
    plans, offboarded = _drop_offboarded(plans)
    for p in offboarded:
        print(f"↷ SKIPPED (offboarded): {p['rec'].key} — "
              f"{OFFBOARDED_KEYS[p['rec'].key]}\n"
              f"   Still on the 'Office Onboarding' tab; nothing here will wire "
              f"it up. To re-enroll, delete its line from "
              f"apply.OFFBOARDED_KEYS.")
    if args.only:
        plans = [p for p in plans if p["rec"].key == args.only]
    if not plans:
        print("No onboarding submissions found (Office Onboarding tab / local "
              "fallback is empty).")
        return 0

    blocked = [p for p in plans if p["problems"]]
    if blocked:
        print("REFUSING to apply — these offices have problems:\n")
        for p in blocked:
            print(f"  ✗ {p['rec'].key}:")
            for pr in p["problems"]:
                print(f"      - {pr}")
        print("\nFix them in the form (resubmit) and re-run.")
        return 1

    by_family: Dict[str, List[dict]] = {}
    sched: Dict[str, dict] = {}
    order_base = 7.90
    for i, p in enumerate(plans):
        rec = p["rec"]
        by_family.setdefault(p["family"], []).append(p["row"])
        sched[rec.report_id()] = _schedule_entry(rec, order_base + i * 0.01)

    mode = "WRITE" if args.write else "DRY-RUN"
    print(f"=== office_onboarding.apply — {mode} — {len(plans)} office(s) ===\n")
    for p in plans:
        rec = p["rec"]
        print(f"  • {rec.key}: {rec.display_label()} -> {_destination(rec)} "
              f"[{rec.family.upper()} / {rec.machine()}]")
        vs = rec.enrolled_views()
        if vs:
            for er in vs:
                print(f"      view {er.key}: {er.view_machine} ({er.view_url[:60]}…)")
        else:
            print("      shared team views only (pure config)")
    print()
    for fam, rows in by_family.items():
        fam_key = "d2d" if fam == "d2d" else "b2b"
        print("  " + _merge_json(ONBOARDED_JSON[fam_key], rows, args.write))
    if args.registry_only:
        print("  schedule_config.json: untouched (--registry-only)")
    else:
        print("  " + _patch_schedule(sched, args.write))
    print("  " + _patch_icd_mappings(plans, args.write))

    if not args.write:
        print("\nDRY-RUN — nothing written. Re-run with --write to apply, then "
              "review `git diff` and commit (nothing is auto-pushed).")
    else:
        print("\n✓ Written. NEXT: review `git diff`, run the office --dry-run on "
              "its machine to verify, then commit + push.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
