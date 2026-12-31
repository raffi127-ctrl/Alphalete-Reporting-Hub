"""Tick OBCL boxes off OwnerVille — Digi Docs, Onboarding Quizzes, UID
Request, Owner Submit.

    python -m automations.obcl_ov_sweep.run            # dry run: say what it WOULD tick
    python -m automations.obcl_ov_sweep.run --tick     # write the ticks
    python -m automations.obcl_ov_sweep.run --only "Marqoun Holland"

Reads the newest `D2D OBCL <m.d>` tab (every chart on it, last week's carried
chart included), then ONE read of OwnerVille's View Progress table (RES-AT&T,
Show All). A box is ticked only when OwnerVille shows every step behind it
done with a date stamp. Ticks go ON only — never off: a hand tick stays.
Blue Ink has its own automation and is not touched. Headshot Photo is shared
with the Headshot Bot (both tick ON only); this catches hand uploads.

Colours: every box it owns is GREEN (done) or LIGHT RED (not done); Owner
Submit is BLUE when it's the only step left, YELLOW when only a pending
background check stands in the way. Owner Submit additionally turns BLUE
once every other OwnerVille step is green (someone needs to go submit them).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import gspread

from automations.obcl_ov_sweep import config, ov_table, sweep

ROOT = Path(__file__).resolve().parents[2]
# RE-EXPORTED from config, where it moved on 2026-11-24 so that wanting this
# path does not mean importing this module (and gspread with it).
PROFILE_DIR = config.PROFILE_DIR
LOG_DIR = ROOT / "output" / "obcl_ov_sweep"


SEARCHED_FILE = LOG_DIR / "last_searched.json"


def search_order(missing, last: dict) -> list:
    """Never-searched first, then oldest search first — so a run cut off by
    config.SEARCH_BUDGET_S hands the next run the people it didn't reach."""
    return sorted(missing, key=lambda p: last.get(p.name, ""))


def _load_searched() -> dict:
    try:
        return json.loads(SEARCHED_FILE.read_text())
    except Exception:                                       # noqa: BLE001
        return {}


def _save_searched(last: dict) -> None:
    try:
        SEARCHED_FILE.parent.mkdir(parents=True, exist_ok=True)
        SEARCHED_FILE.write_text(json.dumps(last, indent=1, sort_keys=True))
    except Exception:                                       # noqa: BLE001
        pass


# WHOSE SWEEP THIS IS BY DEFAULT. The sheet it reads and writes is Alphalete's
# own D2D OBCL (config.SHEET_ID), which predates the per-office onboarding
# board -- so this is Raf's office's tool and not a multi-office one.
ALPHALETE_KEY = "raf"


# WHAT --office DOES, AND WHAT IT DOES NOT.
#
# Megan, 2026-11-24: "the OV sweep would happen on the ECO machine." The thing
# standing in the way was that this job took no office at all, so
# `sessions.session_anywhere` had nothing to route on and always landed on
# the Hub's one-per-box OwnerVille -- the session this job lost its whole
# 30-minute wait to at 08:00 that morning, behind two other reports and a
# second copy of itself.
#
# SO --office PICKS THE SESSION AND THE CAMPAIGN. With `raf` on Raf's own ECO
# machine it reads HIS OwnerVille with HIS login and queues behind nobody.
#
# IT DOES NOT MAKE THIS A MULTI-OFFICE SWEEP, and must not be mistaken for
# one: the SHEET is still Alphalete's D2D OBCL. Another office's equivalent
# already exists and is not this -- it is the `ownerville` step on their own
# onboarding board (`icd_onboarding.run.from_ownerville`), which reads the same
# five columns through the same `ov_table` and writes the board instead of
# Raf's tab. Pointing this job at another office's key would read THEIR
# OwnerVille and tick ALPHALETE'S sheet, so it is refused below.
def _programme(office_key: str) -> str:
    """The campaign to read this office's OwnerVille under.

    Alphalete's is `config.CAMPAIGN`; anybody else's comes off their own
    `ov_program`, never a fallback to ours -- the campaign IS the roster.
    """
    key = str(office_key or "").strip().lower()
    if key in ("", ALPHALETE_KEY, "alphalete"):
        return config.CAMPAIGN
    try:
        from automations.office_admin import config as OC
        o = OC.office(key)
        return (getattr(o, "ov_program", "") or "").strip() if o else ""
    except Exception:          # noqa: BLE001 -- no answer is a refusal, above
        return ""


def _open_tab(tab_name: str = "", office_key: str = ""):
    """Alphalete's D2D OBCL tab. REFUSED for anybody else -- see the note
    above: this job's sheet is Raf's, and another office's five columns are
    filled by the `ownerville` step on their own board."""
    key = str(office_key or ALPHALETE_KEY).strip().lower()
    if key not in ("", ALPHALETE_KEY, "alphalete"):
        raise RuntimeError(
            "this sweep writes Alphalete's D2D OBCL, so it cannot run for %r. "
            "That office's five OwnerVille columns are filled by the "
            "`ownerville` step on their own onboarding board: "
            "python -m automations.icd_onboarding.run --office %s "
            "--only ownerville --write" % (key, key))
    return _open_tab_alphalete(tab_name)


def _open_tab_alphalete(tab_name: str = ""):
    from automations.blueink_docs import roster as bir
    from automations.recruiting_report.fill import open_by_key
    ws = bir.current_tab(open_by_key(config.SHEET_ID), tab_name)
    return ws, ws.get_all_values()


def match(people, reps: dict):
    """{person: ov name} for everyone we can pin to exactly one OV row.
    Ambiguous or absent -> left out (and reported), never guessed."""
    from automations.digi_docs import namematch
    options = list(reps)
    by_norm = {namematch.norm(o): o for o in options}
    out, missing = {}, []
    for p in people:
        exact = by_norm.get(namematch.norm(p.name))
        hit = exact or namematch.resolve(p.name, options)[0]
        if hit:
            out[p.row] = hit
        else:
            missing.append(p)
    return out, missing


SUBMIT_FAILURES: list = []   # [(name, reason)] this pass — for the group text
LUCY_SUBMITTED: list = []    # names Lucy owner-submitted THIS pass
ALERTED: list = []           # [True] once the Megan/Eve alert really posted
OV_BG_SAID: dict = {}        # {_ov_key(person): OV BG word} read THIS pass
ROSTERS: dict = {}           # {charter: (heads, reps)} read THIS pass


def _ov_key(p) -> tuple:
    """Name AND campaign: two people can share a name across the two
    programmes (two Justin Garcias on 11.30, one Spectrum, one AT&T), and
    each must get only its own programme's answer."""
    return (bool(getattr(p, "charter", False)), _key(p))


def _ov_bg_read(people, heads, reps, *, charter: bool,
                complete: bool = False) -> None:
    """Note what OwnerVille's Background Check cell says for each of `people`
    (config.OV_BG_COL). Called once per programme read, with that
    programme's own rows only -- an AT&T read never speaks for a Spectrum
    rep, nor the other way round.

    A BLANK cell is NA (Megan 2026-12-01: "if nothing is there/blank then put
    'NA'"). Somebody the roster does NOT HOLD is left alone, even off a read
    that calls itself complete: at 13:27 on 2026-12-01 Lucy 3's RES-AT&T read
    came back 60 records where it is 203 (the session had just served another
    office's run), and "not found" off that read would have overwritten real
    answers with NA. The one-time fill of the four tabs wrote NA for them from
    a roster checked by hand; the hourly pass only ever writes what it saw.
    `complete` is accepted and deliberately unused for that reason."""
    people = [p for p in people if getattr(p, "ov_bg_col", 0)]
    if not people:
        return
    matched, _missing = match(people, reps)
    for p in people:
        ov_name = matched.get(p.row)
        if not ov_name:
            continue
        word = ov_table.ov_bg_word(heads, reps[ov_name], charter=charter)
        if word:
            OV_BG_SAID[_ov_key(p)] = word


def _ov_bg_write(ws, everyone, live: bool) -> None:
    """Write the OV BG Status cells this pass's reads changed. `everyone` must
    be the FRESH read when live (see RE-READ BEFORE WRITING in main)."""
    ups = sweep.ov_bg_updates(everyone, OV_BG_SAID, _ov_key)
    if not ups:
        if OV_BG_SAID:
            print(f"{config.OV_BG_COL}: up to date ({len(OV_BG_SAID)} read)",
                  flush=True)
        return
    from collections import Counter
    tally = Counter(w for _p, w in ups)
    print(f"{config.OV_BG_COL}: {'wrote' if live else 'would write'} "
          f"{len(ups)} — " + ", ".join(f"{w} {n}" for w, n in tally.items()),
          flush=True)
    if live:
        ws.batch_update(
            [{"range": gspread.utils.rowcol_to_a1(p.row, p.ov_bg_col),
              "values": [[w]]} for p, w in ups],
            value_input_option="RAW")


def ov_bg_other_updates(people, main_people, rosters) -> list:
    """[(person, word)] for the OV BG Status cells on ANOTHER OBCL tab that
    this pass's rosters say should read differently. Pure: `rosters` is
    {charter: (heads, reps)} -- whichever programmes this pass read.

    Same rules as the dated tab. An owner-submitted row is Passed, read or
    not (sweep.ov_bg_updates). Otherwise: a row the roster does not hold is
    left alone (unread is not NA -- see _ov_bg_read); a quit/no-show row is
    left alone; a programme not read this pass leaves its rows alone.

    THE CAMPAIGN comes from the row, as on the dated tab -- except a chart with
    no Campaign column reads AT&T by default, so a name that is Spectrum (and
    only Spectrum) on the dated tab is Spectrum here too. The rolling tab's
    11/30 chart has neither Campaign nor Classroom; without this its Spectrum
    reps would be read off RES-AT&T."""
    from automations.digi_docs import namematch
    spectrum = {namematch.norm(p.name) for p in main_people if p.charter}
    att = {namematch.norm(p.name) for p in main_people if not p.charter}

    def charter(p) -> bool:
        k = namematch.norm(p.name)
        return bool(p.charter) or (k in spectrum and k not in att)

    out = []
    # Owner submitted is Passed, read or not -- see sweep.ov_bg_updates.
    for p in people:
        if (getattr(p, "ov_bg_col", 0) and sweep.past_owner_submit(p)
                and p.ov_bg != ov_table.OV_PASSED):
            out.append((p, ov_table.OV_PASSED))
    live = [p for p in people if getattr(p, "ov_bg_col", 0)
            and not sweep._gone(p.final_status)
            and not sweep.past_owner_submit(p)]
    for prog in (False, True):
        if prog not in rosters:
            continue
        heads, reps = rosters[prog]
        group = [p for p in live if charter(p) == prog]
        if not group:
            continue
        matched, _missing = match(group, reps)
        for p in group:
            ov_name = matched.get(p.row)
            if not ov_name:
                continue
            word = ov_table.ov_bg_word(heads, reps[ov_name], charter=prog)
            if word and word != p.ov_bg:
                out.append((p, word))
    return out


# What Final Status goes back to when a Rejected Owner Submit is unticked: the
# rep showed up and is NOT submitted. The dropdown has no "Rejected".
SHOWED_UP = "Showed Up To CR"

# Charter's resubmit notes read this pass: {OwnerVille name: note}.
SENT_BACK_NOTES: dict = {}


def charter_box_ticks(people, heads, reps) -> list:
    """[(person, OBCL label)] for every config.CHARTER_BOXES box on a Spectrum
    row that OwnerVille's Charter read shows done and the OBCL hasn't ticked.
    Pure. Tick-on only; a gone row is left alone."""
    group = [p for p in people if p.charter and getattr(p, "extra_cols", None)
             and not sweep._gone(p.final_status)]
    if not group or not reps:
        return []
    matched, _missing = match(group, reps)
    out = []
    for p in group:
        ov_name = matched.get(p.row)
        if not ov_name:
            continue
        for label, (how, what) in config.CHARTER_BOXES.items():
            if label not in p.extra_cols or p.extra_ticked.get(label):
                continue
            if ov_table.charter_box_done(heads, reps[ov_name], how, what):
                out.append((p, label))
    return out


def sent_back_updates(people, reps, notes) -> list:
    """[(person, Final Status text)] for Spectrum rows whose Charter Owner
    Submit is sent back (ov_table.owner_submit_rejected) and whose Final
    Status doesn't already say Charter's note. Pure. `notes` = {ov name:
    note}; a sent-back rep whose note could not be read still turns red."""
    group = [p for p in people if p.charter and p.status_col
             and not sweep._gone(p.final_status)]
    if not group or not reps:
        return []
    heads_rows = reps
    matched, _missing = match(group, heads_rows)
    out = []
    for p in group:
        ov_name = matched.get(p.row)
        if not ov_name or ov_name not in notes:
            continue
        note = (notes.get(ov_name) or "").strip() or "sent back (see OwnerVille)"
        text = config.SENT_BACK_PREFIX + note
        if (p.final_status or "").strip() != text:
            out.append((p, text))
    return out


def _read_sent_back_notes(page, everyone, heads, reps) -> dict:
    """{ov name: note} for every Spectrum OBCL row Charter has sent back.
    Opens each one's Set Status window read-only (a handful at most)."""
    from automations.obcl_ov_sweep import owner_submit
    j = ov_table.header_index(heads, "owner submit")
    if j is None:
        return {}
    group = [p for p in everyone if p.charter and not sweep._gone(p.final_status)]
    matched, _missing = match(group, reps)
    out = {}
    for ov_name in sorted(set(matched.values())):
        cells = reps.get(ov_name) or []
        if j < len(cells) and ov_table.owner_submit_rejected(cells[j]):
            try:
                out[ov_name] = owner_submit.sent_back_note(
                    page, ov_name, campaign=config.CHARTER_CAMPAIGN)
            except Exception as e:                          # noqa: BLE001
                out[ov_name] = ""
                print(f"  {ov_name}: sent back; note not read "
                      f"({type(e).__name__})", flush=True)
            print(f"  {ov_name}: Charter sent it back -- "
                  f"{out[ov_name] or '(no note)'}", flush=True)
    return out


def _charter_extras(ws, everyone, live: bool):
    """Charter's own boxes ticked on, and Charter's send-back notes into Final
    Status (red, dropdown off that cell), off a fresh read of the tab. Returns
    the fresh people when it wrote, else `everyone`. Never raises."""
    if True not in ROSTERS:
        return everyone
    try:
        heads, reps = ROSTERS[True]
        fresh = sweep.people(ws.get_all_values())
        ticks = charter_box_ticks(fresh, heads, reps)
        notes = sent_back_updates(fresh, reps, SENT_BACK_NOTES)
        if ticks:
            print(f"{'Ticked' if live else 'Would tick'} Charter boxes off "
                  f"OwnerVille: " + ", ".join(f"{p.name} {c}" for p, c in ticks),
                  flush=True)
        for p, text in notes:
            print(f"{'Final Status' if live else 'Would set Final Status'} "
                  f"{p.name} (row {p.row}) -> {text!r}", flush=True)
        if not live or not (ticks or notes):
            return everyone
        if ticks:
            ws.batch_update(
                [{"range": gspread.utils.rowcol_to_a1(p.row, p.extra_cols[c]),
                  "values": [["TRUE"]]} for p, c in ticks],
                value_input_option="USER_ENTERED")
        if notes:
            reqs = []
            for p, _t in notes:
                rng = {"sheetId": ws.id, "startRowIndex": p.row - 1,
                       "endRowIndex": p.row, "startColumnIndex": p.status_col - 1,
                       "endColumnIndex": p.status_col}
                reqs.append({"setDataValidation": {"range": rng}})
                reqs.append({"repeatCell": {
                    "range": rng,
                    "cell": {"userEnteredFormat": {
                        "backgroundColor": config.SENT_BACK_RED}},
                    "fields": "userEnteredFormat.backgroundColor"}})
            ws.spreadsheet.batch_update({"requests": reqs})
            ws.batch_update(
                [{"range": gspread.utils.rowcol_to_a1(p.row, p.status_col),
                  "values": [[t]]} for p, t in notes],
                value_input_option="RAW")
        return sweep.people(ws.get_all_values())
    except Exception as e:                                  # noqa: BLE001
        print(f"  ⚠ Charter boxes/notes skipped: {type(e).__name__}: "
              f"{str(e)[:160]}", flush=True)
        return everyone


def rejected_unticks(people, rosters) -> list:
    """[person] whose Owner Submit box is ticked while OwnerVille's Owner
    Submit reads REJECTED on the row's own programme. Pure.

    THE ONE OWNER SUBMIT UN-TICK (Megan 2026-12-02: "i want it to be 100%
    accurate of what is on OV"). sweep.stale_ticks never clears Owner Submit,
    because a false untick puts somebody back in the submit queue and a submit
    can't be withdrawn. A Rejected one can't be pressed again -- charter_ready
    and the AT&T path both stop at "rejected" -- so clearing it re-queues
    nothing; leaving it showed four Spectrum reps as owner submitted on
    2026-12-02 while OwnerVille had sent all four back. Only the literal word
    Rejected counts: blank, unread or not on the roster is left alone."""
    out = []
    for prog in (False, True):
        if prog not in rosters:
            continue
        heads, reps = rosters[prog]
        j = ov_table.header_index(heads, "owner submit")
        if j is None:
            continue
        group = [p for p in people if bool(p.charter) == prog
                 and "Owner Submit" in p.cols and p.ticked.get("Owner Submit")]
        if not group:
            continue
        matched, _missing = match(group, reps)
        for p in group:
            ov_name = matched.get(p.row)
            cells = reps.get(ov_name) if ov_name else None
            if cells and j < len(cells) and ov_table.owner_submit_rejected(cells[j]):
                out.append(p)
    return out


def _rejected_unticks(ws, everyone, live: bool):
    """Clear Owner Submit (and Final Status "Owner submitted" -> SHOWED_UP)
    for every rejected_unticks row, off a fresh read of the tab. Backs up
    first. Returns the fresh people when it wrote, else `everyone`, so the
    paint that follows colours what the tab now says. Never raises."""
    try:
        fresh = sweep.people(ws.get_all_values())
        hits = rejected_unticks(fresh, ROSTERS)
        if not hits:
            return everyone
        real = bool(live and config.UNTICK_STALE_LIVE)
        print(f"\n{'UN-TICKING' if real else 'WOULD un-tick'} Owner Submit "
              f"OwnerVille shows REJECTED: "
              + ", ".join(f"{p.name} (row {p.row})" for p in hits), flush=True)
        if not real:
            return everyone
        reset = [p for p in hits if p.status_col and (p.final_status or "")
                 .strip().lower() == sweep.OWNER_SUBMITTED.lower()]
        stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
        backup = (ROOT / "output" /
                  f"obcl-rejected-{ws.title.replace(' ', '-')}-{stamp}.json")
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_text(json.dumps(
            {"tab": ws.title, "when": stamp, "note": "values BEFORE",
             "cleared": [{"row": p.row, "name": p.name,
                          "Owner Submit": "TRUE",
                          "Final Status": p.final_status} for p in hits]},
            indent=2), encoding="utf-8")
        ws.batch_update(
            [{"range": gspread.utils.rowcol_to_a1(p.row, p.cols["Owner Submit"]),
              "values": [["FALSE"]]} for p in hits]
            + [{"range": gspread.utils.rowcol_to_a1(p.row, p.status_col),
                "values": [[SHOWED_UP]]} for p in reset],
            value_input_option="USER_ENTERED")
        print(f"  un-ticked {len(hits)}, Final Status reset {len(reset)} "
              f"(backup {backup})", flush=True)
        return sweep.people(ws.get_all_values())
    except Exception as e:                                  # noqa: BLE001
        print(f"  ⚠ Rejected Owner Submit check skipped: {type(e).__name__}: "
              f"{str(e)[:160]}", flush=True)
        return everyone


def _ov_bg_other_tabs(main_ws, main_people, live: bool) -> None:
    """OV BG Status on the rolling and Funnel tabs (config.OV_BG_OTHER_TABS;
    Megan 2026-12-01, "Yes, all 4 tabs"), off the rosters this pass already
    read for the dated tab. Writes that one column only, each tab read just
    before it is written. Never raises: the dated tab is already done, and a
    side tab's trouble must not fail the sweep. With nothing read this pass
    only the sheet's own rule runs: owner submitted is Passed."""
    for gid in config.OV_BG_OTHER_TABS:
        if gid == getattr(main_ws, "id", None):
            continue
        try:
            ws = main_ws.spreadsheet.get_worksheet_by_id(gid)
            people = sweep.people(ws.get_all_values())
            ups = ov_bg_other_updates(people, main_people, ROSTERS)
            if not ups:
                print(f"{config.OV_BG_COL} on {ws.title}: up to date",
                      flush=True)
                continue
            from collections import Counter
            tally = Counter(w for _p, w in ups)
            print(f"{config.OV_BG_COL} on {ws.title}: "
                  f"{'wrote' if live else 'would write'} {len(ups)} — "
                  + ", ".join(f"{w} {n}" for w, n in tally.items()),
                  flush=True)
            if live:
                ws.batch_update(
                    [{"range": gspread.utils.rowcol_to_a1(p.row, p.ov_bg_col),
                      "values": [[w]]} for p, w in ups],
                    value_input_option="RAW")
        except Exception as e:                              # noqa: BLE001
            print(f"{config.OV_BG_COL} on tab {gid}: skipped "
                  f"({type(e).__name__}: {str(e)[:160]})", flush=True)


def _picture(ws, args) -> None:
    """The hourly picture: drawn every live pass, texted only if it changed.
    Never lets a picture problem fail the sweep — the ticks already landed."""
    if not args.tick:
        return
    try:
        from automations.obcl_ov_sweep import snapshot
        _, values = _open_tab(args.tab or ws.title)
        print(snapshot.after_pass(ws, values, live=args.tick, text=args.text,
                                  failures=SUBMIT_FAILURES,
                                  lucy_new=LUCY_SUBMITTED,
                                  alerted=bool(ALERTED)), flush=True)
    except Exception as e:                                  # noqa: BLE001
        print(f"picture: FAILED ({type(e).__name__}: {str(e)[:200]})",
              flush=True)


def _submit(ready, writes, *, live: bool, office_key: str = ALPHALETE_KEY,
            programme: str = "") -> None:
    """Owner-submit each READY person in OwnerVille (Megan 2026-09-22).

    GATED by config.OWNER_SUBMIT_LIVE: while it is False this is always a dry
    walk up to the confirm box — nobody is submitted and they stay blue. When
    live, only a submit OwnerVille CONFIRMS ("Review in Progress" on a fresh
    re-open) moves someone off blue and ticks the OBCL box."""
    from automations.icd_onboarding import sessions as OVA
    from automations.obcl_ov_sweep import owner_submit
    real = bool(live and config.OWNER_SUBMIT_LIVE)
    if live and not config.OWNER_SUBMIT_LIVE:
        print("  OWNER SUBMIT is GATED (config.OWNER_SUBMIT_LIVE = False) — "
              "dry walk only, nobody submitted", flush=True)
    # WHICHEVER SESSION THIS MACHINE HAS (`icd_onboarding.sessions`). This
    # sweep has no --office: it is Alphalete's own OBCL, so the key is blank
    # and on any Lucy that routes to the Hub's one-per-box OwnerVille exactly
    # as before. On an office's own computer it would be THEIR OwnerVille --
    # which is the point, because the one shared session is what this job lost
    # its whole 30-minute wait to at 08:00 on 2026-11-24, behind
    # focus_office_att, captainship_drafts and a second copy of itself.
    with OVA.session_anywhere(office_key,
                              campaign=programme or _programme(office_key),
                              profile_dir=PROFILE_DIR,
                              log=lambda m: print(m, flush=True)) as page:
        for p in list(ready):
            outcome, detail = owner_submit.submit_one(page, p.name,
                                                      dry_run=not real)
            print(f"  OWNER SUBMIT {outcome.upper()}: {detail}", flush=True)
            if real and outcome == "refused":
                # Megan 2026-09-22: a submit that didn't go through goes in the
                # group text. Detail reads "<Name>: <reason>" — keep the reason.
                SUBMIT_FAILURES.append((p.name, detail.split(": ", 1)[-1]))
            if outcome == "submitted":
                LUCY_SUBMITTED.append(p.name)
            if outcome in ("submitted", "already"):
                writes.append((p, "Owner Submit"))
                ready.remove(p)



def _att_attest(people, *, live: bool) -> None:
    """Tick the AT&T attestations still empty for reps whose bundle somebody
    sent by hand (config.ATT_ATTEST_LIVE). One line per rep in the log, and
    every box actually ticked goes in output/logs/obcl-attest-<date>.jsonl --
    the drug-screen box is an assertion to AT&T, so who got it is kept."""
    if not people:
        return
    from automations.icd_onboarding import sessions as OVA
    from automations.obcl_ov_sweep import owner_submit
    real = bool(live and config.ATT_ATTEST_LIVE)
    print(f"\nAT&T ATTESTATIONS for hand-sent bundles ({len(people)}"
          f"{'' if real else ', DRY WALK'})", flush=True)
    audit = ROOT / "output" / "logs" / f"obcl-attest-{dt.date.today().isoformat()}.jsonl"
    with OVA.session_anywhere(ALPHALETE_KEY, campaign=config.CAMPAIGN,
                              profile_dir=PROFILE_DIR,
                              log=lambda m: print(m, flush=True)) as page:
        for p in people:
            try:
                outcome, detail, ticked = owner_submit.attest_hand_sent(
                    page, p.name, dry_run=not real)
            except Exception as e:                          # noqa: BLE001
                outcome, detail, ticked = "refused", \
                    f"{p.name}: {type(e).__name__}: {e}", []
            print(f"  ATTEST {outcome.upper()}: {detail}", flush=True)
            if real and ticked:
                try:
                    audit.parent.mkdir(parents=True, exist_ok=True)
                    with open(audit, "a", encoding="utf-8") as fh:
                        fh.write(json.dumps({
                            "when": dt.datetime.now().isoformat(timespec="seconds"),
                            "rep": p.name, "row": p.row, "ticked": ticked,
                            "outcome": outcome}) + "\n")
                except Exception:                           # noqa: BLE001
                    pass


def _charter_candidates(everyone) -> list:
    """Spectrum rows the Charter press may look at: Owner Submit not ticked,
    still onboarding, and the OBCL's BG Status saying Passed -- Sterling is the
    truth for the background check, so a Charter row is never pressed on
    OwnerVille's pill alone."""
    return [p for p in everyone
            if p.charter and "Owner Submit" in p.cols
            and not p.ticked.get("Owner Submit")
            and not sweep._gone(p.final_status) and not sweep.no_show(p)
            and "passed" in (p.bg_status or "").lower()]


def _charter_bg_candidates(everyone) -> list:
    """Every Spectrum row still onboarding -- the Background Check box is
    wanted from the day they land on Charter, whatever Sterling says yet."""
    return [p for p in everyone
            if p.charter and not sweep._gone(p.final_status)
            and not sweep.no_show(p)]


def _charter_bg_start(page, people, heads, reps, *, live: bool) -> None:
    """Tick Charter's Background Check box for anyone whose View Progress
    cell says it has not started (Megan 2026-11-30: "each time someone is
    added to charter - that this BG check gets ticked"). Only a NOT-done cell
    opens a Set Status, so a settled week costs one table read, nothing more.
    Never raises: a box that will not tick is logged and the pass goes on."""
    if not people:
        return
    from automations.obcl_ov_sweep import owner_submit
    real = bool(live and config.CHARTER_BG_START_LIVE)
    hcol = next((i for i, h in enumerate(heads)
                 if ov_table._h(h).startswith("background check")), None)
    if hcol is None:
        print("  CHARTER BG START: no Background Check column on "
              f"{config.CHARTER_CAMPAIGN} — skipped", flush=True)
        return
    matched, _missing = match(people, reps)
    for p in people:
        ov_name = matched.get(p.row)
        if not ov_name:
            continue                    # not on Charter yet: nothing to tick
        cells = reps[ov_name]
        cell = cells[hcol] if hcol < len(cells) else {}
        if ov_table.cell_done(cell.get("text", ""), cell.get("html", "")):
            continue
        try:
            bo, bd = owner_submit.start_bg_check(
                page, p.name, campaign=config.CHARTER_CAMPAIGN,
                dry_run=not real)
        except Exception as e:                              # noqa: BLE001
            bo, bd = "refused", f"{p.name}: {type(e).__name__}: {e}"
        print(f"  CHARTER BG START {bo.upper()}: {bd}", flush=True)


def _charter_docs_signed(people, heads, reps) -> list:
    """[(person, "Digi Docs")] for every Spectrum rep whose Charter 4B
    COMPLIANCE cell says signed and whose OBCL box is not ticked yet -- the
    merged "Digi Doc / 4 B" column's tick for a Charter row (see
    config.CHARTER_OWN_READ). Tick-on only."""
    col = next((i for i, h in enumerate(heads)
                if ov_table._h(h).startswith("4b compliance")), None)
    if col is None:
        return []
    matched, _missing = match(people, reps)
    out = []
    for p in people:
        ov_name = matched.get(p.row)
        if not ov_name or "Digi Docs" not in p.cols \
                or p.ticked.get("Digi Docs"):
            continue
        cells = reps[ov_name]
        cell = cells[col] if col < len(cells) else {}
        if ov_table.cell_done(cell.get("text", ""), cell.get("html", "")):
            out.append((p, "Digi Docs"))
            print(f"  {p.name}: Charter 4B signed — ticking Digi Doc / 4 B",
                  flush=True)
    return out


def _charter_verify_all(page, people, heads, reps, *, live: bool) -> list:
    """Tick Charter's Phone Verify + Email Verify for EVERY Spectrum rep on
    Charter whose View Progress cells for them are not done -- not only the
    ones Sterling has passed (Megan 2026-12-07: "When Spectrum reps are added
    to Ownerville, we should be checking already the phone verify as well as
    the email verify"). digi_docs does it with the add and the send; this is
    the backstop for anyone it missed. Returns [(person, label)] for the OBCL
    boxes to tick -- only for a rep OwnerVille now shows COMPLETED on both.
    Never raises."""
    if not people:
        return []
    from automations.obcl_ov_sweep import owner_submit
    cols = [next((i for i, h in enumerate(heads)
                  if ov_table._h(h).startswith(want)), None)
            for want in ("phone verify", "email verify")]
    if None in cols:
        print("  CHARTER VERIFY: no Phone/Email Verify column on "
              f"{config.CHARTER_CAMPAIGN} — skipped", flush=True)
        return []
    real = bool(live and config.CHARTER_VERIFY_LIVE)
    matched, _missing = match(people, reps)
    out = []
    for p in people:
        ov_name = matched.get(p.row)
        if not ov_name:
            continue                    # not on Charter yet: nothing to tick
        cells = reps[ov_name]
        if all(ov_table.cell_done((cells[i] if i < len(cells) else {})
                                  .get("text", ""),
                                  (cells[i] if i < len(cells) else {})
                                  .get("html", ""))
               for i in cols):
            continue                    # already done; the read ticks the OBCL
        try:
            vo, vd = owner_submit.verify_contact(
                page, p.name, campaign=config.CHARTER_CAMPAIGN,
                dry_run=not real)
        except Exception as e:                              # noqa: BLE001
            vo, vd = "refused", f"{p.name}: {type(e).__name__}: {e}"
        print(f"  CHARTER VERIFY {vo.upper()}: {vd}", flush=True)
        if vo in ("verified", "already"):
            out += [(p, "Phone Verify"), (p, "Email Verify")]
    return out


# (person, campaign) whose photo OwnerVille shows MISSING on the programme they
# are on now, and that we could not put there -- their ticked Headshot box is
# wrong. Filled by _switched_photos, cleared off the sheet by _photo_unticks.
PHOTO_MISSING: list = []
PHOTO_MAX_AGE_DAYS = 21     # an older photo may be another rep's, same name
PHOTO_MAX_PER_PASS = 5      # each upload holds the one OwnerVille session


def _switched_photos(page, people, heads, reps, *, campaign: str,
                     live: bool) -> list:
    """Put the headshot on the programme a rep is on NOW.

    Brennan Creech, 2026-12-28: the photo went to RES-AT&T, then the OBCL
    Campaign cell was changed to Spectrum. Charter never got it, the Headshot
    box stayed ticked off the AT&T upload, and Owner Submit waited all day on
    "Upload Documents" with nobody told why. OwnerVille keeps a photo per
    programme, so a switch either way needs it again.

    Only a rep whose pill on THIS programme reads missing, and only with the
    photo the Headshot Bot already made for them this month. Returns the names
    uploaded and read back. Never raises."""
    if not people or not reps:
        return []
    from automations.headshots import ov_upload
    matched, _missing = match(people, reps)
    real = bool(live and config.PHOTO_SWITCH_LIVE)
    sent, tried = [], 0
    for p in people:
        ov_name = matched.get(p.row)
        if not ov_name or ov_table.charter_box_done(
                heads, reps[ov_name], "pill", "photo") is not False:
            continue                    # there already, or no opinion
        why = ""
        try:
            photo = ov_upload.archived_headshot(p.name)
            if photo is not None and (dt.date.today() - dt.date.fromisoformat(
                    photo.parent.name)).days > PHOTO_MAX_AGE_DAYS:
                photo = None
            if photo is None:
                why = "no photo from this month to upload"
            elif tried >= PHOTO_MAX_PER_PASS:
                print(f"  PHOTO {p.name}: next pass", flush=True)
                continue
            elif not real:
                print(f"  PHOTO WOULD UPLOAD: {p.name} -> {campaign}",
                      flush=True)
                continue
            else:
                tried += 1
                res = ov_upload.upload_on_page(page, p.name, photo,
                                               dry_run=False,
                                               campaigns=[campaign])
                if (res.get("status") == "already_uploaded"
                        or (res.get("status") == "uploaded"
                            and res.get("verified"))):
                    sent.append(p.name)
                    print(f"  PHOTO UPLOADED: {p.name} -> {campaign}",
                          flush=True)
                    continue
                why = f"upload came back {res.get('status')}"
        except Exception as e:                              # noqa: BLE001
            why = f"{type(e).__name__}: {str(e)[:120]}"
        PHOTO_MISSING.append((p, campaign))
        print(f"  PHOTO MISSING on {campaign}: {p.name} -- {why}", flush=True)
    return sent


def _photo_unticks(ws, everyone, live: bool):
    """Clear a ticked Headshot Photo box for a SPECTRUM rep whose photo is not
    on Charter and could not be put there (PHOTO_MISSING), so the board shows
    what is holding them up. AT&T rows are sweep.stale_ticks' job. Backs up
    first; returns the fresh people when it wrote. Never raises."""
    names = {_key(p) for p, _c in PHOTO_MISSING if p.charter}
    if not names:
        return everyone
    try:
        fresh = sweep.people(ws.get_all_values())
        hits = [p for p in fresh if p.charter and _key(p) in names
                and "Headshot Photo" in p.cols
                and p.ticked.get("Headshot Photo")
                and not sweep._gone(p.final_status)]
        if not hits:
            return everyone
        real = bool(live and config.UNTICK_STALE_LIVE)
        print(f"\n{'UN-TICKING' if real else 'WOULD un-tick'} Headshot Photo "
              f"not on Charter: "
              + ", ".join(f"{p.name} (row {p.row})" for p in hits), flush=True)
        if not real:
            return everyone
        stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
        backup = (ROOT / "output" /
                  f"obcl-photo-{ws.title.replace(' ', '-')}-{stamp}.json")
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_text(json.dumps(
            {"tab": ws.title, "when": stamp, "note": "values BEFORE",
             "cleared": [{"row": p.row, "name": p.name,
                          "Headshot Photo": "TRUE"} for p in hits]},
            indent=2), encoding="utf-8")
        ws.batch_update(
            [{"range": gspread.utils.rowcol_to_a1(
                p.row, p.cols["Headshot Photo"]),
              "values": [["FALSE"]]} for p in hits],
            value_input_option="USER_ENTERED")
        return sweep.people(ws.get_all_values())
    except Exception as e:                                  # noqa: BLE001
        print(f"  ⚠ Headshot un-tick skipped: {type(e).__name__}: "
              f"{str(e)[:160]}", flush=True)
        return everyone


def _charter_submit(everyone, *, live: bool, only: str = "") -> list:
    """Owner-submit READY Spectrum reps on the Charter campaign (Megan
    2026-11-30). Returns [(person, "Owner Submit")] for every one OwnerVille
    shows submitted -- ours or somebody's by hand -- for the caller to tick.

    Looked up on config.CHARTER_CAMPAIGN, judged on Charter's own checklist
    (ov_table.charter_ready) and pressed with owner_submit.CHARTER_REQUIRED.
    REAL only when OWNER_SUBMIT_LIVE and CHARTER_OWNER_SUBMIT_LIVE are both
    True; otherwise a dry walk that says WOULD SUBMIT."""
    cands = _charter_candidates(everyone)
    bg_cands = _charter_bg_candidates(everyone)
    if only:
        cands = [p for p in cands if p.name.lower() == only.strip().lower()]
        bg_cands = [p for p in bg_cands
                    if p.name.lower() == only.strip().lower()]
    if not cands and not bg_cands:
        return []
    from automations.icd_onboarding import sessions as OVA
    from automations.obcl_ov_sweep import owner_submit
    real = bool(live and config.OWNER_SUBMIT_LIVE
                and config.CHARTER_OWNER_SUBMIT_LIVE)
    print(f"\nCHARTER OWNER SUBMIT ({len(cands)} Spectrum to check"
          f"{'' if real else ', DRY WALK -- config.CHARTER_OWNER_SUBMIT_LIVE'}"
          f")", flush=True)
    out = []
    with OVA.session_anywhere(ALPHALETE_KEY, campaign=config.CHARTER_CAMPAIGN,
                              profile_dir=PROFILE_DIR,
                              log=lambda m: print(m, flush=True)) as page:
        heads, reps, _complete = ov_table.read_table(
            page, campaign=config.CHARTER_CAMPAIGN)
        ROSTERS[True] = (heads, reps)
        SENT_BACK_NOTES.clear()
        try:
            SENT_BACK_NOTES.update(
                _read_sent_back_notes(page, everyone, heads, reps))
        except Exception as e:                              # noqa: BLE001
            print(f"  ⚠ Charter send-back notes skipped: "
                  f"{type(e).__name__}: {str(e)[:120]}", flush=True)
        # Before the BG start below, so the column says what the read found;
        # a box ticked now shows as Passed on the next pass.
        _ov_bg_read(bg_cands, heads, reps, charter=True, complete=_complete)
        _charter_bg_start(page, bg_cands, heads, reps, live=live)
        out_docs = _charter_docs_signed(bg_cands, heads, reps)
        out_docs += _charter_verify_all(page, bg_cands, heads, reps,
                                        live=live)
        if _switched_photos(page, bg_cands, heads, reps,
                            campaign=config.CHARTER_CAMPAIGN, live=live):
            # Read again so a rep held up only by the photo goes through on
            # this same pass.
            heads, reps, _complete = ov_table.read_table(
                page, campaign=config.CHARTER_CAMPAIGN)
            ROSTERS[True] = (heads, reps)
        matched, missing = match(cands, reps)
        for p in missing:
            print(f"  {p.name}: not on {config.CHARTER_CAMPAIGN} — left alone")
        verify_real = bool(live and config.CHARTER_VERIFY_LIVE)
        for p in cands:
            ov_name = matched.get(p.row)
            if not ov_name:
                continue
            state, gaps = ov_table.charter_ready(heads, reps[ov_name])
            # PHONE / EMAIL VERIFY ARE OURS (Megan 2026-11-30) -- tick them
            # first, then judge again, so a rep held up only by those two
            # goes through on this same pass.
            if state == "not_ready" and any(
                    g.upper().startswith(("PHONE VERIFY", "EMAIL VERIFY"))
                    for g in gaps):
                vo, vd = owner_submit.verify_contact(
                    page, p.name, campaign=config.CHARTER_CAMPAIGN,
                    dry_run=not verify_real)
                print(f"  CHARTER VERIFY {vo.upper()}: {vd}", flush=True)
                if vo == "verified":
                    gaps = [g for g in gaps if not g.upper().startswith(
                        ("PHONE VERIFY", "EMAIL VERIFY"))]
                    state = "ready" if not gaps else state
            if state == "already":
                out.append((p, "Owner Submit"))
                print(f"  {p.name}: already submitted on Charter")
                continue
            if state != "ready":
                red = ov_table.red_documents(heads, reps[ov_name])
                print(f"  {p.name}: {state} — {', '.join(gaps)}"
                      + (f" (missing: {', '.join(red)})" if red else ""))
                continue
            outcome, detail = owner_submit.submit_one(
                page, p.name, dry_run=not real,
                campaign=config.CHARTER_CAMPAIGN,
                required=owner_submit.CHARTER_REQUIRED)
            print(f"  CHARTER OWNER SUBMIT {outcome.upper()}: {detail}",
                  flush=True)
            if real and outcome == "refused":
                SUBMIT_FAILURES.append((p.name, detail.split(": ", 1)[-1]))
            if outcome == "submitted":
                LUCY_SUBMITTED.append(p.name)
            if outcome in ("submitted", "already"):
                out.append((p, "Owner Submit"))
    return out + out_docs


ALERT_CHANNEL = "C0BK5PRG259"          # #claudecorrections-and-requests
ALERT_TAGS = ("<@U04G5HJBGFN>", "<@U088E2KJEV8>")   # Megan, Eve


def _alert_failures(live: bool) -> None:
    """Megan 2026-09-22: a submit Lucy couldn't do goes to the alerts channel,
    tagging Megan and Eve, so it gets corrected. One incident thread
    (failure-obcl_owner_submit): a same-day repeat updates it rather than
    posting again. The technical reason lives HERE, not in the group text."""
    if not (live and SUBMIT_FAILURES):
        return
    # A rejection is recruiting's (Megan 2026-12-31); only the rest is ours.
    from automations.obcl_ov_sweep import sent_back_ask
    failures = sent_back_ask.hand_over(
        SUBMIT_FAILURES, log=lambda m: print(m, flush=True))
    if not failures:
        return
    body = [" ".join(ALERT_TAGS) + " — owner submit needs doing by hand in "
            "OwnerVille (then Lucy ticks the OBCL on the next pass):"]
    body += [f"• {n} — {why}" for n, why in failures]
    title = (f"OBCL: couldn't owner submit {len(failures)} "
             f"new start{'s' if len(failures) != 1 else ''} in OwnerVille")
    try:
        from automations.shared import incident_thread as inc
        res = inc.open_or_followup(key="failure-obcl_owner_submit",
                                   title=title, body=body,
                                   channel=ALERT_CHANNEL,
                                   subjects=[n for n, _ in failures],
                                   label="OBCL owner submit")
        if res:
            ALERTED.append(True)
        print(f"  alert {'posted' if res else 'NOT confirmed'}: {title}",
              flush=True)
    except Exception as e:                                  # noqa: BLE001
        print(f"  ⚠ owner-submit alert FAILED to post ({type(e).__name__}: "
              f"{str(e)[:160]})", flush=True)


def _key(p) -> str:
    from automations.digi_docs import namematch
    return namematch.norm(p.name)


def _tint(ws, p, color, column: str = "Owner Submit") -> dict:
    """Background of ONE cell only — a tint never touches the checkbox value.

    updateCells, NOT repeatCell (2026-11-30): Google silently SKIPS repeatCell
    on rows the tab's filter hides, so every pass left filtered-out boxes in
    their old colour -- 12 ticked Headshot boxes sat light red on 11.30 while
    the team had the tab filtered. updateCells lands on hidden rows too
    (blueink_docs.mark, same day)."""
    col = p.cols[column]
    return {"updateCells": {
        "start": {"sheetId": ws.id, "rowIndex": p.row - 1,
                  "columnIndex": col - 1},
        "rows": [{"values": [{"userEnteredFormat": {"backgroundColor": color}}]}],
        "fields": "userEnteredFormat.backgroundColor"}}


def _checkbox_rule(ws, p, column: str, *, clear: bool = False) -> dict:
    """setDataValidation for ONE cell: the checkbox rule back, or (clear=True)
    no rule at all -- what an "RQ" cell needs to show its text cleanly."""
    col = p.cols[column]
    req = {"range": {"sheetId": ws.id, "startRowIndex": p.row - 1,
                     "endRowIndex": p.row, "startColumnIndex": col - 1,
                     "endColumnIndex": col}}
    if not clear:
        req["rule"] = {"condition": {"type": "BOOLEAN"}}
    return {"setDataValidation": req}


def _statuses(ws, everyone, ticked_now, live: bool) -> None:
    """Final Status -> "Owner submitted" once Owner Submit + Blue Ink are both
    ticked. One batched write; the value only, never the cell's formatting."""
    ups = sweep.status_updates(everyone, ticked_now)
    print(f"{'Set' if live else 'Would set'} Final Status to "
          f"{sweep.OWNER_SUBMITTED!r}: {len(ups)}"
          + (f" — {', '.join(p.name for p in ups)}" if ups else ""))
    if live and ups:
        _restore_status_cells(ws, everyone, [p for p in ups if sweep.sent_back(p)])
        ws.batch_update(
            [{"range": gspread.utils.rowcol_to_a1(p.row, p.status_col),
              "values": [[sweep.OWNER_SUBMITTED]]} for p in ups],
            value_input_option="USER_ENTERED")


def _restore_status_cells(ws, everyone, rows) -> None:
    """A sent-back rep is submitted again: put the Final Status dropdown back
    (copied from a row that still has it) and clear the red. Never raises --
    the status word still lands without it."""
    if not rows:
        return
    try:
        donor = next((p for p in everyone if p.status_col
                      and not sweep.sent_back(p)), None)
        reqs = []
        for p in rows:
            dst = {"sheetId": ws.id, "startRowIndex": p.row - 1,
                   "endRowIndex": p.row, "startColumnIndex": p.status_col - 1,
                   "endColumnIndex": p.status_col}
            if donor:
                src = {"sheetId": ws.id, "startRowIndex": donor.row - 1,
                       "endRowIndex": donor.row,
                       "startColumnIndex": donor.status_col - 1,
                       "endColumnIndex": donor.status_col}
                reqs.append({"copyPaste": {"source": src, "destination": dst,
                                           "pasteType": "PASTE_DATA_VALIDATION"}})
            reqs.append({"repeatCell": {
                "range": dst,
                "cell": {"userEnteredFormat": {"backgroundColor": {
                    "red": 1, "green": 1, "blue": 1}}},
                "fields": "userEnteredFormat.backgroundColor"}})
        ws.spreadsheet.batch_update({"requests": reqs})
    except Exception as e:                                  # noqa: BLE001
        print(f"  ⚠ Final Status dropdown not restored: {type(e).__name__}",
              flush=True)


def _paint(ws, everyone, ticked_now, ready_rows, live: bool,
           bg_pending_rows=(), sheet_only: bool = False, rq_rows=()) -> None:
    """Green = ticked, blue = ready for Owner Submit, light red = not done —
    all four sweep columns, every active person, one batch_update."""
    plan = sweep.paint_plan(everyone, ticked_now, ready_rows, bg_pending_rows,
                            sheet_only=sheet_only, rq_rows=rq_rows)
    n = {k: sum(1 for *_, col in plan if col is v) for k, v in
         (("green", config.DONE_GREEN), ("blue", config.READY_BLUE),
          ("yellow", config.BG_PENDING_YELLOW), ("red", config.NOT_FOUND_RED),
          ("grey", config.NOT_APPLICABLE_GREY),
          ("rq", config.UID_RQ_GREEN))}
    print(f"{'Painted' if live else 'Would paint'}: green {n['green']}, "
          f"blue {n['blue']}, yellow {n['yellow']}, light red {n['red']}, "
          f"green RQ {n['rq']}, "
          f"grey (Charter, doesn't apply) {n['grey']}")
    if live and plan:
        ws.spreadsheet.batch_update({"requests":
            [_tint(ws, p, color, c) for p, c, color in plan]})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tick", action="store_true",
                    help="write the ticks (default: dry run)")
    ap.add_argument("--tab", default="", help="OBCL tab (default: newest)")
    ap.add_argument("--only", default="", help="one person, 'First Last'")
    ap.add_argument("--show", action="store_true", help="visible browser")
    ap.add_argument("--text", action="store_true",
                    help="after a live pass, text the picture to ORIENTATION "
                         "CREW - Real IF it changed (the hourly wrapper sets it)")
    ap.add_argument("--submit", action="store_true",
                    help="owner-submit anyone READY in OwnerVille — gated by "
                         "config.OWNER_SUBMIT_LIVE (dry walk while False)")
    ap.add_argument("--paint-only", action="store_true",
                    help="colour the boxes off the sheet alone — no OwnerVille")
    ap.add_argument("--office", default=ALPHALETE_KEY,
                    help="whose OwnerVille to read it with, by ECO office key "
                         "(default %s). It picks the SESSION and the CAMPAIGN, "
                         "not the sheet -- see WHAT --office DOES in the module "
                         "note." % ALPHALETE_KEY)
    args = ap.parse_args(argv)
    OV_BG_SAID.clear()
    ROSTERS.clear()
    SENT_BACK_NOTES.clear()
    PHOTO_MISSING.clear()

    office_key = str(args.office or ALPHALETE_KEY).strip().lower()
    programme = _programme(office_key)
    if not programme:
        # THE CAMPAIGN IS THE ROSTER. Falling back to Alphalete's would look an
        # ICD's new start up on somebody else's campaign, find nobody, and
        # report "not in OwnerVille" -- the wrong answer to act on. Same
        # refusal `presses` makes, for the same reason.
        print("%s has no ov_program set — refusing rather than reading "
              "Alphalete's campaign" % office_key, flush=True)
        return 2

    ws, values = _open_tab(args.tab, office_key)
    everyone = sweep.people(values)
    todo = sweep.to_check(everyone)
    if args.only:
        todo = [p for p in todo if p.name.lower() == args.only.strip().lower()]
    print(f"{ws.title}: {len(everyone)} people, {len(todo)} with an open box "
          f"({', '.join(config.COLUMNS)})", flush=True)
    if args.paint_only:
        _statuses(ws, everyone, (), args.tick)
        _paint(ws, everyone, (), (), args.tick, sheet_only=True)
        return 0
    if not todo:
        # Nothing to look up — still colour every box by its tick.
        if args.submit and office_key == ALPHALETE_KEY \
                and (_charter_candidates(everyone)
                     or _charter_bg_candidates(everyone)):
            # A Spectrum rep ready for Owner Submit has no AT&T box open, so
            # this branch is exactly where they would otherwise be skipped.
            try:
                cw = _charter_submit(everyone, live=args.tick,
                                     only=args.only or "")
                _alert_failures(args.tick)
            except Exception as e:                          # noqa: BLE001
                cw = []
                print(f"  ⚠ Charter owner submit skipped: "
                      f"{type(e).__name__}: {str(e)[:120]}", flush=True)
            if args.tick and (cw or OV_BG_SAID):
                ws, values = _open_tab(args.tab or ws.title, office_key)
                fresh = sweep.people(values)
                where = {_key(p): p for p in fresh}
                cw = [(where[_key(p)], c) for p, c in cw
                      if _key(p) in where and c in where[_key(p)].cols]
                if cw:
                    ws.batch_update(
                        [{"range": gspread.utils.rowcol_to_a1(p.row, p.cols[c]),
                          "values": [["TRUE"]]} for p, c in cw],
                        value_input_option="USER_ENTERED")
                everyone = fresh
            if not args.only:
                everyone = _rejected_unticks(ws, everyone, args.tick)
                everyone = _photo_unticks(ws, everyone, args.tick)
                everyone = _charter_extras(ws, everyone, args.tick)
            _ov_bg_write(ws, everyone, args.tick)
            if not args.only:
                _ov_bg_other_tabs(ws, everyone, args.tick)
            _statuses(ws, everyone, [(p.row, c) for p, c in cw], args.tick)
            _paint(ws, everyone, [(p.row, c) for p, c in cw], (), args.tick)
            _picture(ws, args)
            if args.tick:
                _record_delivery(ws.title, "Charter owner submit pass only")
            return 0
        _statuses(ws, everyone, (), args.tick)
        _paint(ws, everyone, (), (), args.tick)
        _picture(ws, args)
        if args.tick:
            _record_delivery(ws.title, "nothing to look up -- every box colored")
        return 0

    import time
    t0 = time.monotonic()
    from automations.icd_onboarding import sessions as OVA
    # Same routing as the submit above. `--show` still opens a window on a
    # Lucy; on an office machine it is IGNORED, because a browser on the
    # owner's screen is never a flag's call -- the session opens one only when
    # a sign-in needs it ([[feedback_eco_runs_in_background]]).
    with OVA.session_anywhere(office_key, campaign=programme,
                              profile_dir=PROFILE_DIR,
                              headless=not args.show,
                              log=lambda m: print(m, flush=True)) as page:
        heads, reps, complete = ov_table.read_table(page, campaign=programme)
        matched, missing = match(todo, reps)
        if missing and not complete:
            # ONLY WHEN THE READ FELL SHORT. The search box fires the same
            # getStatus request as the page load and filters the answer in the
            # browser, so it can only ever return somebody who is already in
            # what we read. Against a complete roster it is 20s per person to
            # be told again that they are not there -- measured 2026-11-21:
            # 11 people, 370s, 0 found, all 11 genuinely not enrolled in the
            # programme. It earns its keep only when the read was partial,
            # which is what the rendered table used to give us.
            # Page 1 is all the browser ever gets (server-side table); ask the
            # search about each person still missing, one at a time — within
            # config.SEARCH_BUDGET_S, least recently searched first (see there).
            t1 = time.monotonic()
            last = _load_searched()
            queue = search_order(missing, last)
            searched = 0
            for p in queue:
                if time.monotonic() - t1 >= config.SEARCH_BUDGET_S:
                    break
                try:
                    ov_table.lookup_person(page, p.name, heads, reps)
                except Exception as e:                      # noqa: BLE001
                    print(f"  {p.name}: search failed ({type(e).__name__})")
                last[p.name] = dt.datetime.now().isoformat(timespec="seconds")
                searched += 1
            _save_searched(last)
            matched, missing = match(todo, reps)
            left = len(queue) - searched
            print(f"  searched {searched} one by one in "
                  f"{time.monotonic() - t1:.0f}s — {len(missing)} still not "
                  f"found" + (f" ({left} not searched this run: time budget "
                              f"{config.SEARCH_BUDGET_S}s, next run picks them "
                              f"up first)" if left else ""), flush=True)
            # Only then is the shortfall covered. A run that ran out of budget
            # left people genuinely unread, and `complete` gates the untick --
            # the one write here that destroys somebody's work. Claiming a
            # complete read because we MEANT to search everybody is how a
            # half-read table comes to look like an office that has done
            # nothing. (Since 2026-11-21 read_table returns the whole roster
            # in one request, so this path is the fallback, not the norm.)
            if not left:
                complete = True
        elif missing:
            # A complete roster that simply does not hold these people. They
            # are not unread -- they are not enrolled in this programme -- so
            # the read stays complete and they are reported, not searched.
            pass
        if office_key == ALPHALETE_KEY and complete and _switched_photos(
                page, [p for p in todo if not p.charter
                       and not sweep._gone(p.final_status)
                       and not sweep.no_show(p)],
                heads, reps, campaign=programme, live=args.tick):
            heads, reps, complete = ov_table.read_table(
                page, campaign=programme)
            matched, missing = match(todo, reps)
    ROSTERS[False] = (heads, reps)
    # OV BG Status for EVERY AT&T row still onboarding, not just the ones with
    # an open box: the roster read above already holds them all, so it costs
    # nothing, and an owner-submitted rep's cell should say Passed too.
    _ov_bg_read([p for p in everyone if not p.charter
                 and not sweep._gone(p.final_status)
                 and (not args.only
                      or p.name.lower() == args.only.strip().lower())],
                heads, reps, charter=False, complete=complete)
    writes, log, ready, bg_wait, unticks, rq = [], [], [], [], [], []
    attest = []
    for p in todo:
        ov_name = matched.get(p.row)
        if not ov_name:
            continue
        cells = reps[ov_name]
        done = ov_table.done_columns(heads, cells)
        new = sweep.earned(p, done)
        for col in new:
            writes.append((p, col))
        if sweep.uid_requested(p, done):
            rq.append(p)
        # Boxes the sheet claims that OwnerVille says are NOT done. Only on a
        # COMPLETE read: half a View Progress looks exactly like a person who
        # has done nothing, and this is the one write here that destroys work.
        if complete:
            for col in sweep.stale_ticks(p, done):
                unticks.append((p, col))
        state = ov_table.owner_submit_state(heads, cells)
        is_ready = state == "ready"
        owed = ([] if p.charter or sweep._gone(p.final_status)
                or sweep.no_show(p) else ov_table.attest_owed(heads, cells))
        if owed:
            attest.append(p)
        if "Owner Submit" in p.open_columns and "Owner Submit" not in new:
            if state == "ready":
                ready.append(p)
            elif state == "bg_pending":
                bg_wait.append(p)
        # Why NOT ready, not just that they aren't. "nothing new" used to be the
        # whole answer, so "why hasn't <name> been owner submitted?" could only
        # be answered by opening OwnerVille by hand (Megan, 2026-09-28).
        gaps = (ov_table.missing_for_owner_submit(heads, cells)
                if "Owner Submit" in p.open_columns and not is_ready else [])
        log.append({"row": p.row, "obcl": p.name, "ov": ov_name,
                    "done": done, "tick": new, "ready": is_ready,
                    "waiting_on": gaps,
                    "cells": {h.replace("\n", " "): c["text"].replace("\n", " ")
                              for h, c in zip(heads, cells)}})
        mark = ", ".join(new) if new else "nothing new"
        if ready and ready[-1] is p:
            mark += "  🔵 ready for Owner Submit"
        elif bg_wait and bg_wait[-1] is p:
            mark += "  🟡 only the background check is pending"
        elif gaps is None:
            mark += ("  ⚪ a View Progress column could not be read — no "
                     "opinion on whether they're ready")
        elif gaps:
            # Named in OwnerVille's own wording, so it can be found on the page.
            mark += "  ⏳ OwnerVille still needs: " + ", ".join(gaps)
        if owed:
            mark += "  ✍ bundle out, attestations empty: " + ", ".join(owed)
        print(f"  row {p.row:>3}  {p.name:<28} → {mark}")

    for p in missing:
        print(f"  row {p.row:>3}  {p.name:<28} ⚠ not found in OwnerVille "
              f"({config.CAMPAIGN}) — left alone")
    if missing:
        print(f"NOT FOUND ({len(missing)}): "
              + "; ".join(f"{p.name} (row {p.row})" for p in missing))
    if not complete:
        print("  ⛔ View Progress read was INCOMPLETE — anyone not found above "
              "may simply not have been read.")

    by_col = {c: sum(1 for _, x in writes if x == c) for c in config.COLUMNS}
    print(f"\n{'Ticked' if args.tick else 'Would tick'}: "
          + ", ".join(f"{c} {n}" for c, n in by_col.items())
          + f"  ({len(writes)} boxes, {len(missing)} not found)")
    print(f"{'Painted' if args.tick else 'Would paint'} Owner Submit blue "
          f"(ready to submit): {len(ready)}"
          + (f" — {', '.join(p.name for p in ready)}" if ready else ""))

    untick_live = args.tick and config.UNTICK_STALE_LIVE
    if unticks:
        verb = "UN-TICKING" if untick_live else "WOULD un-tick"
        print(f"\n{verb} {len(unticks)} box(es) the sheet claims and "
              f"OwnerVille does not:")
        for p, col in unticks:
            print(f"  row {p.row:>3}  {p.name:<28} {col}")
        if not untick_live:
            print("  (gated: config.UNTICK_STALE_LIVE = False — nothing "
                  "cleared. Read the list, then flip it.)")
    elif complete:
        print("\nNo stale ticks: every box on the tab matches OwnerVille.")

    if ready and args.submit:
        _submit(ready, writes, live=args.tick, office_key=office_key,
                programme=programme)
        _alert_failures(args.tick)
    if attest and args.submit and office_key == ALPHALETE_KEY:
        try:
            _att_attest(attest, live=args.tick)
        except Exception as e:                              # noqa: BLE001
            print(f"  ⚠ AT&T attestations skipped: {type(e).__name__}: "
                  f"{str(e)[:120]}", flush=True)
    # SPECTRUM: its own campaign, its own checklist (see _charter_submit).
    if args.submit and office_key == ALPHALETE_KEY:
        try:
            writes += _charter_submit(everyone, live=args.tick,
                                      only=args.only or "")
            _alert_failures(args.tick)
        except Exception as e:                              # noqa: BLE001
            print(f"  ⚠ Charter owner submit skipped: {type(e).__name__}: "
                  f"{str(e)[:120]}", flush=True)
    # RE-READ BEFORE WRITING (2026-09-21, 7:22pm). The OwnerVille part takes
    # minutes; someone deleted last week's chart and inserted a Classroom
    # column meanwhile, and colours painted at the rows/columns read at the
    # START landed on Blue Ink, above the header and below the table. So the
    # tab is read again here and every tick + colour is placed by NAME on the
    # fresh read. A person who moved is found where they are now; one who
    # vanished is skipped.
    if args.tick:
        ws, values = _open_tab(args.tab or ws.title)
        fresh = sweep.people(values)
        where = {_key(p): p for p in fresh}
        writes = [(where[_key(p)], c) for p, c in writes
                  if _key(p) in where and c in where[_key(p)].cols]
        # Same relocation for un-ticks: a row that moved is found where it is
        # now, one that vanished is dropped rather than cleared blind.
        unticks = [(where[_key(p)], c) for p, c in unticks
                   if _key(p) in where and c in where[_key(p)].cols]
        ready = [where[_key(p)] for p in ready if _key(p) in where]
        bg_wait = [where[_key(p)] for p in bg_wait if _key(p) in where]
        rq = [where[_key(p)] for p in rq
              if _key(p) in where and sweep.UID_COL in where[_key(p)].cols
              and not where[_key(p)].ticked.get(sweep.UID_COL)]
        everyone = fresh
    if untick_live and unticks:
        # BACK UP FIRST. Overwriting a mapped cell is allowed; doing it with no
        # way back is not, and nobody can tell from the tab what a box said an
        # hour ago.
        stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
        backup = (ROOT / "output" /
                  f"obcl-unticks-{ws.title.replace(' ', '-')}-{stamp}.json")
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_text(json.dumps(
            {"tab": ws.title, "when": stamp, "note": "values BEFORE un-ticking",
             "cleared": [{"row": p.row, "name": p.name, "column": c,
                          "was": "TRUE"} for p, c in unticks]},
            indent=2), encoding="utf-8")
        print(f"  backup of what was cleared: {backup}")
        ws.batch_update(
            [{"range": gspread.utils.rowcol_to_a1(p.row, p.cols[c]),
              "values": [["FALSE"]]} for p, c in unticks],
            value_input_option="USER_ENTERED")
        print(f"  un-ticked {len(unticks)} box(es).")

    if args.tick and writes:
        # A UID cell that held "RQ" has NO checkbox rule (cleared below, so the
        # text shows without Sheets' red invalid-value corner). Put the
        # checkbox back before ticking it, or TRUE lands as the word "TRUE".
        back = [_checkbox_rule(ws, p, sweep.UID_COL) for p, c in writes
                if c == sweep.UID_COL
                and (p.cell_text.get(c, "") or "").strip().upper() == "RQ"]
        if back:
            ws.spreadsheet.batch_update({"requests": back})
        ws.batch_update(
            [{"range": gspread.utils.rowcol_to_a1(p.row, p.cols[c]),
              "values": [["TRUE"]]} for p, c in writes],
            value_input_option="USER_ENTERED")   # so the checkbox ticks
    if rq:
        print(f"{'Wrote' if args.tick else 'Would write'} green RQ (UID "
              f"requested, not back from AT&T): "
              + ", ".join(p.name for p in rq), flush=True)
    if args.tick and rq:
        # RQ IS TEXT, SO THE CELL LOSES ITS CHECKBOX RULE (Megan 2026-11-30:
        # "we need to remove the data validation from these boxes" -- text in
        # a checkbox cell wears a red invalid corner). The tick above puts the
        # checkbox back when AT&T's UID arrives.
        ws.spreadsheet.batch_update({"requests": [
            _checkbox_rule(ws, p, sweep.UID_COL, clear=True) for p in rq]})
        ws.batch_update(
            [{"range": gspread.utils.rowcol_to_a1(p.row, p.cols[sweep.UID_COL]),
              "values": [["RQ"]]} for p in rq],
            value_input_option="RAW")
    if not args.only:
        everyone = _rejected_unticks(ws, everyone, args.tick)
        everyone = _photo_unticks(ws, everyone, args.tick)
        everyone = _charter_extras(ws, everyone, args.tick)
    _ov_bg_write(ws, everyone, args.tick)
    if not args.only:
        _ov_bg_other_tabs(ws, everyone, args.tick)
    _statuses(ws, everyone, [(p.row, c) for p, c in writes], args.tick)
    # Every box we tick also turns green (Megan 2026-09-21: "checkmark the box
    # and turn it green") — which is also what clears an Owner Submit blue.
    _paint(ws, everyone, [(p.row, c) for p, c in writes],
           [p.row for p in ready], args.tick, [p.row for p in bg_wait],
           rq_rows=[p.row for p in rq])

    _picture(ws, args)

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    (LOG_DIR / f"{stamp}{'' if args.tick else '_dry'}.json").write_text(
        json.dumps({"tab": ws.title, "tick": args.tick, "complete": complete,
                    "headers": heads, "people": log,
                    "missing": [p.name for p in missing],
                    "ready_for_owner_submit": [p.name for p in ready]}, indent=1))
    if args.tick and complete:
        _record_delivery(ws.title, "%d box(es) ticked, %d ready for owner submit"
                         % (len(writes), len(ready)))
    return 0 if complete else 2


def _record_delivery(tab: str, note: str) -> None:
    """Today's manifest = the proof shared/delivery_check looks for.

    11/16-11/18: failure-obcl_ov_sweep stayed open across clean passes --
    "ran clean, but nothing can confirm it DELIVERED" -- because this sweep
    wrote no manifest (icd_onboarding had the same hole until 11/11). Only a
    --tick pass that read the whole OwnerVille table records one, so a dry
    run or a short read never fakes the proof. `verify` stays null on
    purpose (schedule_config): owner-submit failures have their own ticket.
    Never raises."""
    try:
        from automations.shared import run_manifest
        run_manifest.write_manifest("obcl_ov_sweep", succeeded=[tab],
                                    note="%s: %s" % (tab, note))
    except Exception as e:  # noqa: BLE001 — the proof must never fail the run
        print("manifest skipped: %s: %s — the sheet is written, but a failure "
              "ticket won't close itself" % (type(e).__name__, str(e)[:120]))


if __name__ == "__main__":
    sys.exit(main())
