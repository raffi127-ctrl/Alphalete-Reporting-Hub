"""Which offices get the Sunday Weekly Knock Dispositions board.

TWO SOURCES, ONE GATE (Megan 2026-08-22):

  * Raf's office — the explicit RAF row below. Live first, alone.
  * Every office ALREADY enrolled for the daily Knocks/Time-Gaps board in
    its metrics thread — DERIVED from office_metrics' declarative table
    (the same SECTION_OVERRIDES → onboarding-subset → default-all logic the
    runner applies), so an office that enrolls later auto-appears here with
    its channel, header label, and ownerville name. No second list to
    maintain.

  INCLUDE_ENROLLED is the go-live gate: False until Raf says take it live
  (flip it — or set WKD_INCLUDE_ENROLLED=1 to test the derivation). While
  False, enabled() returns only the RAF row.

Row fields (the explicit row and derived rows share this shape):
  name             ownerville office name (impersonation + alias lookup) —
                   for derived rows this is knocks_office, same as the
                   daily knocks scrape uses.
  ov               "master" (Raf: the rhidalgo login IS office 11280) or
                   "impersonate".
  campaign_id      TeleMapper campaign pin (sticky-campaign guard); "3" =
                   RES AT&T. Empty for NDS offices (no fiber campaign).
  pss_owner        Owner Name to slice from the D2D PSS crosstab; None =
                   apps not wired for this office (NDS offices — their
                   sales live in the NDS workbook, not DailyRepBDreportpull)
                   → apps columns render blank + the post is flagged —
                   unless nds_owner is set.
  nds_owner        NDS offices only (None elsewhere): the owner whose sales
                   are read from the NDS workbook (apps.nds_rep_apps_for_owner)
                   AND the D2D PSS crosstab, summed — the same two sources the
                   captainship boards add for an NDS captain, because an NDS
                   office can still sell fiber (Isaiah knocks RES AT&T).
                   pss_owner stays None for them on purpose: it is also the
                   Focus Report tab fallback in weekly_knocks_focus, and the
                   no-data SKIP branch in run.py keys on it.
  channel_id/channel_name/header_label
                   where this office's Sunday Metrics thread lives; empty
                   channel_id = the default #alphalete-sales.
  slack_token_file cross-workspace bot token file (trang → FRESH SUCCESS):
                   run.py posts that office with the token from
                   ~/.config/recruiting-report/<file> (same file the office
                   runner uses); if the file's missing on the machine the
                   office is skipped loudly, never failed.
"""
from __future__ import annotations

import os

INCLUDE_ENROLLED = True     # Raf's go-wide, 2026-08-22: "for everyone
                            # else's metrics thread, let's go ahead and do
                            # this for them on Sunday"

RAF = {
    "name": "Rafael Hidalgo", "ov": "master", "campaign_id": "3",  # see _campaign_for
    "pss_owner": "Rafael Hidalgo",
    "channel_id": "", "channel_name": "#alphalete-sales",
    "header_label": "", "slack_token_file": "",
}

# Chan Park gets NO Sunday board of his own (Megan 2026-09-20: "that knocks
# for other offices needs to be retired - we don't need it at all. Chan's
# comparison numbers are on all the other knock reports"). He is NOT in
# all_offices(), so this report never pulls him and never opens a thread for
# him.
#
# HOW WE GOT HERE: his board used to ride 'Knocks for other offices', the
# thread the daily other_office_knocks report opened each morning. That
# report was retired 2026-09-19 at Rafael's request, so on Sunday 9/20 THIS
# report opened a thread under the retired report's name in #alphalete-sales
# and its #alphalete-lvl1-chat mirror. The name is gone with the board.
#
# THE DICT STAYS — DO NOT DELETE IT. captainship_drafts/knock_dispo_images.py
# imports CHAN (name / ov / campaign_id) to pull his week for the teal
# 'CHAN PARK TOTAL' comparison row on the CAPTAINSHIP emails, and
# COMPARE_TOTALS_EVERYONE below keeps that same comparison on every office's
# knock board. Both are untouched by this — Megan: "This should NOT change
# ANYTHING on the captainship emails though for Chan." Deleting the dict, or
# emptying COMPARE_TOTALS_EVERYONE, is what would break them.
CHAN = {
    "name": "Chan Park", "ov": "impersonate", "campaign_id": "3",
    "pss_owner": "Chan Park",
    "channel_id": "", "channel_name": "#alphalete-sales",
    "header_label": "", "slack_token_file": "",
}

# Both spellings of the enrollment key resolve to the knocks/gaps board
# (runner's OWNER_KEY_TO_SLUG maps "knocks" → "knocks_gaps").
_KG = {"knocks", "knocks_gaps"}

# Enrolled offices EXCLUDED from this report by name (office_metrics keys).
# (drew was here from 2026-08-22 — "Precision Management is reworking their
# Slack workspace" — and came back 2026-11-17, see _FORCE_INCLUDE_KEYS.)
_EXCLUDED_KEYS: set[str] = set()

# Offices that get THIS board even though they carry no Knocks/Time-Gaps
# section in office_metrics, so the derivation above would skip them.
#
# drew (Megan 2026-11-17, "Add Drew back"). Precision Management's reps do
# not disposition in ownerville — that is why drew_metrics has no daily
# knocks board at all (SECTION_OVERRIDES, Megan 2026-09-28: "he doesn't use
# the dispos in OV so prob won't have knock data") — so deleting his line
# from _EXCLUDED_KEYS alone would have changed nothing. His office DOES
# record knock TIMES: Lucy's gap call-outs fire in
# #precision-management-att-sales off the same ownerville Time Tracker this
# board reads ("65+ min since a door", 2026-11-14). So he gets the reduced
# knock-times + gaps board, the same shape isaiah (wireless) gets; his sales
# come from the NDS workbook (nds_owner, 2026-12-14).
# If the Time Tracker comes back empty he is SKIPPED, not posted blank
# (run.py's no-data branch for a pss_owner=None office) — the standing
# never-post-blank rule holds either way.
#
# This turns on the WEEKLY board only; his daily metrics thread is
# untouched. To give him the daily knocks board too, add "knocks" to
# SECTION_OVERRIDES["drew"] in office_metrics/offices.py instead — then he
# derives in here on his own and this line can go.
_FORCE_INCLUDE_KEYS = {"drew"}

# TEMPORARY (Megan 2026-08-23, "we will prob want this removed in a few
# weeks"): host office → other offices whose TOTALS row is appended under
# the host's OFFICE TOTALS. REMOVE by deleting the entry — nothing else
# to touch. (Raf's original Chan-on-mine ask graduated to EVERYONE below.)
COMPARE_TOTALS: dict[str, list[str]] = {}

# TEMPORARY (Raf via Megan, 2026-08-23 evening — "prob be removed in a few
# weeks"): these offices' totals rows append under EVERY board's OFFICE
# TOTALS (the office itself excluded), drawn teal so the guest row reads
# apart. Chan's office leads production; Raf wants everyone comparing
# against it. REMOVE by emptying this list — nothing else to touch.
COMPARE_TOTALS_EVERYONE: list[str] = ["Chan Park"]


def compare_targets(host: str) -> list[str]:
    """The offices whose totals ride under `host`'s board — per-host
    entries first, then the everyone-list (never the host itself)."""
    out = list(COMPARE_TOTALS.get(host, []))
    for t in COMPARE_TOTALS_EVERYONE:
        if t.lower() != host.lower() and t not in out:
            out.append(t)
    return out


def _campaign_for(name: str) -> str:
    """The TeleMapper campaign for `name`, from the ONE place that decides it.

    Imported lazily: knocks_pull pulls in the ownerville/patchright stack at
    module scope, and this module is imported by things that only want the
    roster. A failure here keeps the historical default rather than silently
    dropping the pin — an unpinned session is exactly the drift this is for.
    """
    try:
        from automations.rashad_metrics.knocks_pull import campaign_for_office
    except Exception:  # noqa: BLE001
        return "3"
    return campaign_for_office(name)


def enrolled_offices() -> list[dict]:
    """WKD rows for every office whose metrics thread already carries the
    Knocks/Time-Gaps board — mirrors the runner's section resolution:
    a committed SECTION_OVERRIDES entry wins (empty = posts nothing), else
    an onboarding subset, else the default = every board (which includes
    knocks_gaps). _FORCE_INCLUDE_KEYS offices join regardless."""
    from automations.office_metrics import offices as OM
    out: list[dict] = []
    for key, o in OM.OFFICES.items():
        if key in _EXCLUDED_KEYS:
            continue
        if key in OM.SECTION_OVERRIDES:
            has_kg = bool(_KG & {str(s) for s in OM.SECTION_OVERRIDES[key]})
        else:
            enrolled = (OM.ONBOARDED_EXTRA.get(key, {})
                        .get("enrolled_reports") or [])
            has_kg = (not enrolled) or bool(_KG & {str(s) for s in enrolled})
        if not has_kg and key not in _FORCE_INCLUDE_KEYS:
            continue
        # Room still held for an ECO sign-up (placeholder = Megan's DM user
        # id): nowhere real to post yet. Posting there failed Miguel's
        # Sunday board with channel_not_found (2026-11-08). It appears on
        # its own once the sign-up gives the office a room.
        if (str(o.channel_id).startswith("U")
                or "held" in str(o.channel_name).lower()):
            continue
        nds = bool(getattr(o, "nds", False)) or key in OM.NDS_OFFICES
        _name = o.knocks_office or o.owner
        out.append({
            "name": _name,
            "ov": "impersonate",
            # NOT derived from `nds` any more. NDS describes the BUSINESS, not
            # the campaign: Isaiah is NDS and still knocks RES AT&T (Megan
            # checked his ownerville picker 2026-08-25 — BASE Energy / RES
            # AT&T / RES-ENERGYWELL). Skipping his pin left the session free
            # to drift onto another campaign and return zero rows silently.
            # knocks_pull owns the answer so both knocks reports agree.
            "campaign_id": _campaign_for(_name),
            # NDS sales live in the NDS workbook, not the D2D PSS — so an
            # NDS office reads them through nds_owner (run.py sums both
            # workbooks for it). Megan 2026-12-14, after Dana Iverson's board
            # posted "INCOMPLETE: apps not wired (NDS)": "we shouldn't be
            # posting blank stuff for them".
            "pss_owner": None if nds else o.owner,
            "nds_owner": o.owner if nds else None,
            "channel_id": o.channel_id,
            "channel_name": o.channel_name,
            "header_label": o.header_label,
            "slack_token_file": (
                o.slack_token_file
                or OM.CROSS_WS_TOKEN_FILES.get(key, "")),
        })
    return out


def all_offices() -> list[dict]:
    include = (INCLUDE_ENROLLED
               or os.environ.get("WKD_INCLUDE_ENROLLED", "") == "1")
    # CHAN is deliberately absent — see the note on the dict above.
    rows = [dict(RAF)]
    if include:
        seen = {r["name"].lower() for r in rows}
        for r in enrolled_offices():
            if r["name"].lower() in seen:
                continue
            seen.add(r["name"].lower())
            rows.append(r)
    return rows


# Carlos Hidalgo's LOCAL office (11580), B2B (Carlos in #a-players-b2b,
# 2026-09-28: "sunday if i could get a disposition on the rep level for monday
# - saturday with totals and averages on the aplayers and sales slack" — "not
# for the captainship, for the local office"). He knocks BOTH B2B campaigns
# (knocks_pull.MULTI_CAMPAIGN), so it is one board per campaign — one row
# each, told apart by "key" (the pull/cache/output id); "name" stays the
# owner ownerville impersonates. The AT&T row keeps the bare name as its key
# on purpose: the captainship build caches Carlos's week under that name with
# the same AT&T pin, so this report reads it instead of re-pulling.
# b2b=True: no apps columns (B2B sales aren't in the D2D PSS) and no Chan
# comparison row (a D2D office's totals mean nothing next to a B2B grid).
# own_run=True: LIVE since Carlos OK'd the sample (2026-09-28, "This is great
# thank you!"), but NOT in Lucy 1's Sunday run — it has its own scheduler
# entry, weekly_knock_dispositions_carlos_b2b, on LUCY 2. Lucy 2 is logged in
# as Carlos (chidalgo) and read BOTH campaigns; Lucy 1's impersonated sample
# the same day came back with Box only. Its own report_id keeps its manifest
# and its incident apart from the Lucy 1 run's.
# WHERE THEY GO (Eve 2026-09-28): the same room and thread as his daily ICD
# knocks boards (icd_alerts.knocks_post) — #a-players-b2b, inside that day's
# "Knocks and Dispositions" thread (Carlos 2026-09-24 asked for one thread a
# day there). Titles match those boards: "Carlos's Local Office (B2B Box)".
# ALSO loose in #alphalete-gp-sales — Carlos asked for "the aplayers and sales
# slack", and that room takes his daily boards loose, not threaded.
CARLOS_ROOM = "C0AJQA8P716"                       # #a-players-b2b
CARLOS_SALES_ROOM = "C07J46MQNUX"                 # #alphalete-gp-sales
CARLOS_REPORT_ID = "weekly_knock_dispositions_carlos_b2b"
CARLOS_THREAD = "Knocks and Dispositions"         # = knocks_post.THREAD_TITLE

CARLOS_B2B = [
    {"key": "Carlos Hidalgo", "name": "Carlos Hidalgo", "ov": "impersonate",
     "campaign_id": "2", "pss_owner": None, "b2b": True,
     "board_title": "Carlos's Local Office (B2B AT&T)", "own_run": True,
     # A-PLAYERS STOPPED (Carlos 2026-10-28) — gp-sales loose, as before.
     "channel_id": CARLOS_SALES_ROOM, "channel_name": "#alphalete-gp-sales",
     "thread_title": "", "header_label": "",
     "also_channels": [], "report_id": CARLOS_REPORT_ID,
     "hub_card": "b2b_dispositions",
     "slack_token_file": ""},
    {"key": "Carlos Hidalgo (B2B Box)", "name": "Carlos Hidalgo",
     "ov": "impersonate", "campaign_id": "16", "pss_owner": None, "b2b": True,
     "board_title": "Carlos's Local Office (B2B Box)", "own_run": True,
     # A-PLAYERS STOPPED (Carlos 2026-10-28) — gp-sales loose, as before.
     "channel_id": CARLOS_SALES_ROOM, "channel_name": "#alphalete-gp-sales",
     "thread_title": "", "header_label": "",
     "also_channels": [], "report_id": CARLOS_REPORT_ID,
     "hub_card": "b2b_dispositions",
     "slack_token_file": ""},
    # NDS (RES AT&T OOF, id 1) — Carlos 2026-10-26: "saturdays ... with the
    # last knocks board sent can we also get one that combines everyday of
    # the week". Run by nds_oof on Saturday after the 5:30 board (key_only:
    # the Sunday `--office "Carlos Hidalgo"` run must NOT pick it up).
    # Posts into Saturday's "NDS Knocks Board" thread in #alphalete-gp-sales;
    # nds_oof texts the same picture to his two chats.
    {"key": "Carlos Hidalgo (NDS)", "name": "Carlos Hidalgo",
     "ov": "impersonate", "campaign_id": "1", "pss_owner": None, "b2b": True,
     "board_title": "NDS Knocks Board — Mon–Sat", "own_run": True,
     "key_only": True,
     "channel_id": CARLOS_SALES_ROOM, "channel_name": "#alphalete-gp-sales",
     "thread_title": "NDS Knocks Board", "header_label": "",
     "also_channels": [], "report_id": CARLOS_REPORT_ID,
     "hub_card": "nds_oof",
     "slack_token_file": ""},
]


def own_office_owner() -> str | None:
    """The owner whose office THIS machine's ownerville login already is
    (fleet: Lucy 2 = chidalgo = Carlos Hidalgo), or None. Only a machine that
    carries a .machine-profile marker answers — an unmarked box defaults to
    "Lucy 1" in session_holder, and guessing wrong here means reading the
    wrong office."""
    try:
        from automations.shared import fleet
        from automations.shared import session_holder as sh
        if not sh._MACHINE_MARKER.read_text().strip():
            return None
        m = fleet.get(sh._this_machine())
        return (m.owner_display_name or None) if m else None
    except Exception:  # noqa: BLE001 — no answer = impersonate as usual
        return None


def for_this_login(rows: list[dict], owner: str | None) -> list[dict]:
    """A B2B row whose owner IS the session's login reads it as master — there
    is nobody to impersonate (Lucy 2 is logged in as Carlos, 2026-09-28: the
    sample ran there because Lucy 1's queue was stuck). Pure."""
    if not owner:
        return rows
    return [dict(r, ov="master") if (r.get("b2b")
            and r["name"].lower() == owner.lower()) else r for r in rows]


def key_of(cfg: dict) -> str:
    """The id a row is pulled, cached and rendered under — "key" when the
    owner has more than one board (Carlos's two campaigns), else the name."""
    return cfg.get("key") or cfg["name"]


def enabled(only: list[str] | None = None) -> list[dict]:
    """The offices this run covers. `only` (from --office) filters by key
    (= name for every one-board office), case-insensitively — an unknown name
    is a loud error, not a silent skip. own_run rows join only when named
    — "Carlos Hidalgo" names both of his campaign boards."""
    rows = [r for r in all_offices() if not r.get("own_run")]
    if not only:
        return rows
    rows = rows + [dict(r) for r in CARLOS_B2B]
    by_name: dict[str, list[dict]] = {}
    for r in rows:
        by_name.setdefault(key_of(r).lower(), []).append(r)
        if (r.get("own_run") and r["name"].lower() != key_of(r).lower()
                and not r.get("key_only")):
            by_name.setdefault(r["name"].lower(), []).append(r)
    out, unknown = [], []
    for w in only:
        hit = by_name.get(w.lower())
        (out.extend(x for x in hit if x not in out) if hit
         else unknown.append(w))
    if unknown:
        raise SystemExit(
            f"Unknown office(s) {unknown} — not in the active set "
            f"{[key_of(r) for r in rows]}. (Enrolled offices join the set "
            "when INCLUDE_ENROLLED / WKD_INCLUDE_ENROLLED=1 is on.)")
    return out
    out, unknown = [], []
    for w in only:
        row = by_name.get(w.lower())
        (out.append(row) if row else unknown.append(w))
    if unknown:
        raise SystemExit(
            f"Unknown office(s) {unknown} — not in the active set "
            f"{[r['name'] for r in rows]}. (Enrolled offices join the set "
            "when INCLUDE_ENROLLED / WKD_INCLUDE_ENROLLED=1 is on.)")
    return out
