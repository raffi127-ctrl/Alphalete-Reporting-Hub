"""Per-captain configuration for the 12 Captainship Report drafts.

12 drafts in 4 flavors (roster + brand colors confirmed by Eve 2026-07-17):
  rafael  (1) — Raf's Captainship: NI churn + Wireless churn
  fiber   (5) — Wayne / Starr / Chan / Tony / Sahil: 10 sections (see below)
  b2b     (3) — Carlos / Eveliz / Luis: NI churn (5 buckets, incl 120)
  nds     (3) — Khalil / Colten / Jairo: NI churn

Section layout is declared TWICE, index-aligned: _INTRO holds the wording the
reader sees (Eve's list, emoji and all) and SECTION_KINDS says what each of
those lines renders. Adding a section means adding one line to BOTH.

Where each kind comes from:
  product_summary / units      sales_board.py + sheet_shot.py (Sales Board)
  fiber_activation             fiber_png.py (the daily Fiber Activations PNG)
  cancel_tableau / teamstats_  tableau_shot.py (rafael / b2b / nds only)
  churn_ni / churn_wireless    churn_images.py over the churn render engines
  box:<slot>                   box_images.py + daily_box_render.py — the
                               one-column-per-day boxes the cancel-rate,
                               activation-rate and ABP/6-days runs fill
  knock_dispo                  knock_dispo_images.py — one Weekly Knock
                               Dispositions board per OWNER in the captainship
                               (weekly_knock_dispositions reused as a library;
                               rafael-only for now — add the kind + intro line
                               to another flavor and it joins, nothing else).
                               SUN+MON only — see SECTION_DAYS.
  daily_knocks                 knock_dispo_images.py too — YESTERDAY's combined
                               Total Knocks board per owner, with a captainship
                               summary (Chan comparison row) first. Every day.

Churn sources reference the EXISTING open_ws_* helpers + tab constants so
tab names are never hardcoded (and we don't trip on the en-dash/hyphen
mismatch in the spec — the real tabs use a hyphen).
"""
from __future__ import annotations

import datetime as dt
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from automations.captainship_churn import fill as _cap
from automations.owners_metrics_churn import fill as _own
from automations.new_internet_churn import render as _ni_render
from automations.wireless_churn import render as _wl_render

# Bucket render order. B2B tabs carry a 5th (120); the others stop at 90.
# render_all_sections only emits sections it actually finds, so listing
# 120 here is harmless for the 4-bucket captains.
BUCKET_ORDER = ("0-30", "30", "60", "90", "120")

# Body intros, verbatim per the spec. rafael/fiber greet "Hello, team!";
# b2b/nds greet "Hi, team!". Rendered as an ordered list in the email.
_INTRO = {
    # Rafael went from 4 sections to 9 on 2026-07-30 (Eve's list, verbatim
    # including the emoji). Like the fiber drafts, the Tableau Cancel-Rates shot
    # is replaced by the two cancel-rate BOXES we now fill daily, and four more
    # boxes join: ABP % (his 'Captainship - ABP' tab, NOT the local-office one),
    # activation 0-30 / 30-60 and
    # 6+ days out. His order differs from fiber's — churn sits between the
    # cancel rates and the ABP block — so the two lists are kept separate
    # rather than shared.
    "rafael": ("Hello, team! Below you'll find:", [
        "Product Summaries Of Sales 💰",
        "New Int 0-30 Day Cancel Rate ⚠️",
        "New Int 30-60 Day Cancel Rate 🚨",
        "New Internet Ongoing Churn Metrics 🌐",
        "Wireless Ongoing Churn Metrics 🛜",
        "ABP % Ongoing Report 💳",
        "0-30 Day Ongoing Activation Rate ▶️",
        "30-60 Day Ongoing Activation Rate 🚀",
        "Ongoing 6+ Days Sales Rate 🤝🏻",
        # Raf's Loom 11/26 ("Penetration Rate per Fiber Owner"): item 10 of
        # the body: Raf's screenshot of Tableau Market Expectations for the
        # captain's owners, captain left out (penetration_shot.py). The daily
        # captainship_penetration tabs keep filling; their box:penetration is
        # declared on the BoxSources but not shown in the email.
        "Penetration Report 📍",
        # 2026-08-23 evening (Raf's Slack: "add the daily knocks to everyones
        # captainship emails … and have Chan's comparison in there"): the
        # daily combined knocks board, once per owner, EVERY day — a daily
        # overall summary first (teal Chan comparison row), then each ICD
        # broken out below it (Megan). Index-aligned with "daily_knocks" in
        # SECTION_KINDS["rafael"] below.
        "2nd Rounds Done By The Owner 🗣️",
        "Daily Knocks (per owner) 🚪",
        # 2026-08-23 (Raf's Loom): the Sunday per-rep knock board, once per
        # owner in his captainship. Stays index-aligned with the
        # "knock_dispo" kind appended to SECTION_KINDS["rafael"] below.
        # SUN+MON ONLY (SECTION_DAYS): Tue–Sat this line AND its section
        # disappear from the email entirely.
        "Weekly Knock Dispositions (per owner) 🚪",
    ]),
    # Fiber went from 4 sections to 10 on 2026-07-29 (Eve's list, verbatim
    # including the emoji): the Tableau Cancel-Rates shot is replaced by the
    # two cancel-rate BOXES we now fill daily, Wireless churn joins, and the
    # four new metric boxes (ABP, activation 0-30 / 30-60, 6+ days) close it.
    "fiber": ("Hello, team! Below you'll find:", [
        "Product Summaries Of Sales 💰",
        "Captainship Fiber Activations ✅",
        "New Int 0-30 Day Cancel Rate ⚠️",
        "New Int 30-60 Day Cancel Rate 🚨",
        "New Internet Ongoing Churn Metrics 🌐",
        "Wireless Ongoing Churn Metrics 🛜",
        "ABP % Ongoing Report 💳",
        "0-30 Day Ongoing Activation Rate ▶️",
        "30-60 Day Ongoing Activation Rate 🚀",
        "Ongoing 6+ Days Sales Rate 🤝🏻",
        # Raf's Loom 11/26 ("Penetration Rate per Fiber Owner"): item 10 of
        # the body: Raf's screenshot of Tableau Market Expectations for the
        # captain's owners, captain left out (penetration_shot.py). The daily
        # captainship_penetration tabs keep filling; their box:penetration is
        # declared on the BoxSources but not shown in the email.
        "Penetration Report 📍",
        # LOS DOS BLOQUES DE KNOCKS VOLVIERON AL FLAVOR FIBER (Eve 2026-08-25),
        # ahora con COBERTURA PARCIAL explícita. Historia corta: entraron el
        # 23/8, salieron el 24/8 porque 16 de los 35 ICDs de estas cinco
        # capitanías no estaban en el Office Access de la cuenta del reporte
        # (rhidalgo) y cada uno pintaba una caja AMARILLA que frena el envío
        # del reporte entero (run.py, guard 2). El 25/8 Eve pidió el acceso
        # para esos 16 y decidió no esperar a tenerlos todos: "construí los
        # reportes con las oficinas que ya tenemos y andá agregando a medida
        # que nos otorgan acceso".
        # Lo que hace viable el parcial son dos cosas, las dos ya en el
        # código y ninguna con lista de oficinas que mantener:
        #   * un ICD sin acceso NO va al correo (Eve 2026-08-25: "esas 12
        #     oficinas no las vamos a incluir por ahora aunque hayamos pedido
        #     los accesos"). knock_dispo_images.is_access_gap lo detecta y lo
        #     saca de la lista; queda en el LOG y en el rótulo de los totales.
        #     Si NINGUNA oficina de la capitanía es alcanzable, la sección sale
        #     como una nota GRIS que lo dice — nunca la amarilla, que llevaría
        #     PENDING_MARK y retendría el correo entero de ese capitán;
        #   * los boards se arman sobre el roster del Org Sales Board, así que
        #     el día que ownerville otorga una oficina la impersonación deja de
        #     fallar y ese ICD aparece solo — no hay allowlist que tocar. El
        #     rótulo "(N of M ICDs)" de la fila de totales es lo que impide
        #     leer un total parcial como si fuera el de la capitanía entera.
        # Quién sigue el goteo de accesos: automations/knocks_access_watch.
        "2nd Rounds Done By The Owner 🗣️",
        "Daily Knocks (per owner) 🚪",
        # SUN+MON ONLY, igual que en el de Rafael (SECTION_DAYS): de martes a
        # sábado esta línea Y su sección desaparecen del correo.
        "Weekly Knock Dispositions (per owner) 🚪",
    ]),
    # B2B churn switched to WIRELESS 2026-08-19 (Eve) — the four B2B tabs are
    # filled from the wireless slice of CHURNRATES now, so the section title and
    # the churn blocks below say Wireless. NDS has ONE churn (no NI/Wireless split).
    "b2b": ("Hi, team! Below you'll find:", [
        "Product Summary Of Sales",
        "⚠️Captain Team Stats Breakout ⚠️",
        "💰Wireless Ongoing Churn Metrics 💰",
        # Carlos 2026-09-28 ("is it possible to get an End of week disposition
        # report?"; Megan: put it in the captainship emails), and the same day
        # Eve added the daily knocks too — none of these 26 offices got a
        # knocks report before (Carlos's own office only via Slack). Same two
        # lines as every other flavor; both attachment-only, the weekly
        # SUN+MON, and PREVIEW_KINDS holds both back until Eve's "roll out".
        "2nd Rounds Done By The Owner 🗣️",
        "Daily Knocks (per owner) 🚪",
        "Weekly Knock Dispositions (per owner) 🚪",
    ]),
    "nds": ("Hi, team! Below you'll find:", [
        "Product Summary Of Sales",
        "⚠️Captain Team Stats Breakout ⚠️",
        # Sin "New Internet" (Eve 2026-11-22): NDS tiene UN solo churn (lineas
        # wireless NEW/PORT de CHURNRATES); el de dos churns es Fiber. Con ese
        # titulo el revisor vio que coincidia con Wireless y freno los 3 mails.
        "💰Ongoing Churn Metrics 💰",
        # Raf 2026-12-08 (Slack, "NDS captainship report"): activation rate en
        # el mail. La fuente NDS (log de nds_activation_rate) trae 10-19 /
        # 20-29 / 30-60, no 0-30. Un box por ventana, una fila por dueño.
        # Colten 12/8 pidió dos ventanas; Eve 2026-12-09: al mail van solo
        # 20-29 y 30-60. 10-19 se sigue llenando en la tab/log, no se manda.
        # Nombre = la ventana REAL de Tableau, nunca "0-30"/"60 days" (Eve
        # 2026-12-09: si un número no les cierra, no puede parecer que
        # renombramos el dato). test_nds_activation_labels lo fija.
        "Activation Rate, 20-29 Days (New/Port) ▶️",
        "Activation Rate, 30-60 Days (New/Port) 🚀",
        # Los dos bloques de knocks entran a NDS el 2026-09-15 (Eve: "megan
        # dice que creo el knocks report (daily y weekly) para las capitanias
        # de NDS ... podemos agregarlas a sus daily captainship emails?"). Mismo
        # texto que en fiber: es la misma seccion y el mismo lector la busca
        # con el mismo nombre. Indice-alineados con SECTION_KINDS["nds"].
        "2nd Rounds Done By The Owner 🗣️",
        "Daily Knocks (per owner) 🚪",
        # SUN+MON ONLY (SECTION_DAYS) y solo como PDF adjunto
        # (ATTACHMENT_ONLY_KINDS), igual que en los otros flavors.
        "Weekly Knock Dispositions (per owner) 🚪",
    ]),
}


# Ordered content-kind per section, index-aligned to each flavor's _INTRO
# item list. email_build renders each kind from the image bundle:
#   product_summary   -> §1: PS screenshot + "CAPTAINSHIP UNITS:" + unit charts
#   fiber_activation   -> the daily Fiber Activations PNG for this captain
#   cancel_tableau     -> Tableau Cancel-Rates shot (filtered to this team)
#   teamstats_tableau  -> Tableau Captain Team Stats Breakout shot (this person)
#   churn_ni / churn_wireless -> the rendered churn bucket images
#   box:<slot>         -> a one-column-per-day metrics box (see BOX_SOURCES),
#                         rendered by box_images/daily_box_render
#   knock_dispo        -> per-owner Weekly Knock Dispositions boards
#                         (knock_dispo_images.py) — sub-heading + board PNG per
#                         owner in the captainship. Scope another flavor in by
#                         adding this kind (+ its intro line) to that flavor.
#   owner_second_rounds -> 2nd rounds each owner did, ranked in the captainship
#                         (owner_second_rounds.py)
#   daily_knocks       -> per-owner DAILY combined knocks boards + captainship
#                         summary (knock_dispo_images.py again) — same
#                         sub-heading + PNG shape as knock_dispo.
# Where every section's images land, shared by the capture step and the build
# so a build can REUSE what the capture already pulled (knock_dispo_images'
# manifest). Stable across runs on a machine and swept by the OS, never by us:
# an image is a rebuildable artifact, and the manifest refuses any entry whose
# file is gone.
RENDER_DIR = Path(tempfile.gettempdir()) / "captainship_drafts_render"


SECTION_KINDS = {
    "rafael": ["product_summary",
               "box:cancel-0-30", "box:cancel-30-60",
               "churn_ni", "churn_wireless",
               "box:abp", "box:activation-0-30", "box:activation-30-60",
               "box:six-days", "penetration", "owner_second_rounds",
               "daily_knocks", "knock_dispo"],
    # daily_knocks + knock_dispo joined fiber 2026-08-23 (Megan: Raf's
    # captains ARE the fiber flavor). NOT b2b/nds: their offices knock other
    # campaigns / wireless-shaped disposition tables, so the fiber knock
    # scrape doesn't fit them yet — scope them in here (+ intro lines) once
    # their shapes are handled.
    # daily_knocks + knock_dispo VOLVIERON 2026-08-25 con cobertura parcial —
    # ver el comentario largo en _INTRO["fiber"]. Índice-alineados con las dos
    # últimas líneas de ese intro, en el mismo orden que en "rafael".
    "fiber":  ["product_summary", "fiber_activation",
               "box:cancel-0-30", "box:cancel-30-60",
               "churn_ni", "churn_wireless",
               "box:abp", "box:activation-0-30", "box:activation-30-60",
               "box:six-days", "penetration", "owner_second_rounds",
               "daily_knocks", "knock_dispo"],
    # churn_WIRELESS since 2026-08-19: the four B2B tabs are filled from the
    # wireless slice now, so render_captain labels their buckets "Wireless
    # Churn" and run.py sorts them into churn_wireless. Leaving this at
    # churn_ni asked for a list that is now always empty, and the section
    # fell back to the "could not be captured" note in all four B2B drafts
    # while the images sat rendered on disk (Eve 2026-08-19).
    # daily_knocks + knock_dispo joined b2b 2026-09-28 (Carlos asked for the
    # weekly, Eve added the daily). The daily board already draws both B2B
    # grids (render_owner_daily_board); the weekly pull sums B2B talk-tos over
    # the same parts the daily does and refuses a B2B pin that didn't take.
    # No apps columns (B2B sales are not in the D2D PSS crosstab), no Chan line
    # (he is fiber), no disposition breakdown on the daily SUMMARY (each
    # owner's board has it). Behind PREVIEW_KINDS until Eve rolls it out.
    "b2b":    ["product_summary", "teamstats_tableau", "churn_wireless",
               "owner_second_rounds", "daily_knocks", "knock_dispo"],
    # daily_knocks + knock_dispo joined nds 2026-09-15. What kept them out
    # ("wireless-shaped disposition tables") is handled now: the per-owner
    # daily board picks its columns by the row shape
    # (knock_dispo_images.render_owner_daily_board — wireless, gaps-only and
    # house offices all live under these three captains), the summary drops
    # the Talk-To split it can't read, and owner_cfgs leaves the D2D apps off
    # (NDS sales are not in the PSS crosstab). B2B joined 2026-09-28, weekly
    # only (see "b2b" above).
    "nds":    ["product_summary", "teamstats_tableau", "churn_ni",
               "box:nds-act-20-29", "box:nds-act-30-60",
               "owner_second_rounds", "daily_knocks", "knock_dispo"],
}


# Which WEEKDAYS a section kind builds on (date.weekday(): Mon=0 … Sun=6).
# A kind absent here runs every day — every pre-existing section is absent, so
# every other flavor and day is untouched by this table existing.
#
# knock_dispo is SUN+MON only (Raf 2026-08-23: "Monday should re duplicate
# sundays post so I can see it again in the email and use it one on ones").
# Both days resolve to the SAME completed Mon–Sat week — knock_dispo_images
# .week_window anchors on yesterday's completed week — so Monday's boards are
# a true re-show of Sunday's, never the new week's empty one. On the other
# five days the section vanishes from the draft entirely: no heading, no
# pending note, no intro bullet (Captain.sections_on drops the pair before
# either the capture or the email builder ever sees it).
SECTION_DAYS = {
    "knock_dispo": (6, 0),     # Sunday + Monday
}


# Sections that still RUN but no longer render in the email body — they ship as
# an attachment instead. Rafael, via Eve 2026-09-01: the Weekly Knock
# Dispositions boards come out of the body ("saquemos el weekly disposition del
# cuerpo del mail") and stay only as the PDF that has been attached every day
# since 2026-08-27 (weekly_pdf).
#
# WHY THIS IS NOT JUST DELETING THE KIND. The capture step resolves what to
# pull through Captain.sections_on, and weekly_pdf prints the PNGs that capture
# writes. Drop knock_dispo from SECTION_KINDS and Sunday stops pulling the
# weekly boards at all — the attachment would go with it. So the kind stays in
# the flavor (capture unchanged, Sun+Mon gate unchanged) and only the BODY
# skips it, via Captain.body_sections_on.
#
# It also takes ~17 board images out of the Sun/Mon message, which was the one
# near Gmail's 25MB ceiling (weekly_pdf's PAGE_MAX_PX note) — the daily PDFs
# added the same day spend that headroom.
#
# 2026-09-25: the DAILY Knocks boards follow (Rafael, email to Eve: "I think
# we're good to remove the knocks within the email body, it makes the
# scrolling so long… The attachments are what the guys are going to for their
# knocks"). Same reasoning: capture unchanged, the combined + per-owner daily
# PDFs (daily_pdf) keep printing the same PNGs. What a failed owner used to
# show in the body — the pending note run.py's send guard greps — is kept as a
# short line by email_build._attachment_only_notes, so a broken pull still
# holds the send instead of shipping one PDF short.
ATTACHMENT_ONLY_KINDS = {"knock_dispo", "daily_knocks"}


# Sections declared for a flavor but held back until Eve's "looks good, roll
# out" (CLAUDE.md: preview before rollout). A kind listed here is DROPPED by
# Captain.sections_on — so the scheduled capture doesn't pull it, the email
# doesn't show it, and nothing that derives captainships from sections_on
# (weekly_knocks_focus) picks it up — unless the run asked for previews:
# `--preview-kinds` on captainship_knocks / captainship_drafts sets the env
# var below. Rolling out = deleting the flavor's entry here.
PREVIEW_KINDS: Dict[str, set] = {
    # Penetration Report (Raf 11/26) ROLLED OUT 2026-11-30 (Eve: "prendela
    # para todas las capitanias de fiber"), once SmartCircle connected the
    # Account Captain Email filter to Market Expectations (11/27).
    "b2b": {"daily_knocks", "knock_dispo"},     # 2026-09-28
    # NDS activation boxes (Raf 2026-12-08) ROLLED OUT the same day (Eve:
    # "commit + push y prendelo") after the Khalil sample.
}
PREVIEW_ENV = "CAPTAINSHIP_PREVIEW_KINDS"


def previews_on() -> bool:
    import os
    return os.environ.get(PREVIEW_ENV, "").strip() == "1"


def kind_runs_on(kind: str, today: "dt.date") -> bool:
    """Does section `kind` build on `today`? True unless SECTION_DAYS says
    that weekday is off."""
    days = SECTION_DAYS.get(kind)
    return days is None or today.weekday() in days


@dataclass(frozen=True)
class ChurnSource:
    """One block of churn images: a worksheet + which render module draws
    it + a label prefix shown above each bucket image in the email."""
    open_ws: Callable          # () -> gspread Worksheet
    render_mod: object         # new_internet_churn.render or wireless_churn.render
    label: str                 # e.g. "New Internet Churn" / "Wireless Churn"
    brand_title: bool = True   # paint the title bar in the captain's brand
                               # color; False keeps the render's own default
                               # (e.g. Rafael's Wireless stays the std blue)
    title_prefix: str = ""     # override the words in the title bar, e.g.
                               # "WIRELESS CHURN" -> "WIRELESS CHURN - 30 DAY".
                               # Use when the DATA changed product but the block
                               # keeps its renderer: the B2B tabs went wireless
                               # 2026-08-19 and must keep the owner-colored
                               # New Internet look (Eve). Empty = the render
                               # module's own title.
    fiber_tiers: bool = False  # add each owner's Fiber churn tier + $ per sale
                               # to the images. Fiber captainships (Raf's
                               # Loom 2026-10-29; all fiber since Eve 2026-11-05).
    wireless_tier_legend: bool = False  # draw the Wireless tier pay legend
                               # (0-30 + 90 Day buckets, $ per port line vs
                               # 3-3) on top of every bucket image. Raf
                               # #l10-alphalete 2026-11-12. wireless_churn.tier_legend.


@dataclass(frozen=True)
class BoxSource:
    """One ONE-COLUMN-PER-DAY metrics box, rendered by box_images.

    These are the boxes the daily cancel-rate / activation-rate / ABP+6-days
    runs fill. All three fill modules return the same section dict shape
    (header_row / office_avg_row / rep_header_row / rep_rows), which is why one
    renderer covers all six sections."""
    open_ws: Callable          # () -> gspread Worksheet
    find: Callable             # ws -> {box key: section dict}
    box: str                   # which box on that tab
    title: str                 # title-bar text inside the image
    slot: str                  # matches the 'box:<slot>' kind + the cid slot
    cache_key: str             # boxes sharing a tab share this, so the
                               # worksheet is opened once per captain
    col_step: int = 1          # sheet columns per DAY: 1 on the fiber tabs
                               # (% only), 2 on Rafael's and the ABP tab, whose
                               # day is a %+units pair with the date merged
                               # across it
    sales_team: str = ""       # set = draw each owner's 30-day sales beside the
                               # name (cancel_rate.sales_log), for this team
    avg_label: str = "Captainship Avg"   # the roll-up row's name in the image;
                               # the local-office ABP tab says 'Office Avg'


def _fiber_boxes(slug: str) -> List[BoxSource]:
    """The six metric boxes on a fiber captain's three tabs.

    Imported lazily inside the function so `config` stays importable even if
    one of the newer report modules is mid-refactor — a broken import here
    would take all 12 drafts down, not just six sections."""
    from functools import partial
    from automations.captainship_cancel_rate import fill as _cx, captains as _cxc
    from automations.captainship_activation_rate import fill as _ax
    from automations.captainship_abp_6days import fill as _bx
    from automations.captainship_penetration import fill as _px

    cancel_tab = _cxc.BY_SLUG[slug].tab
    return [
        BoxSource(partial(_cx.open_ws, cancel_tab), _cx.find_sections, "0-30",
                  "NEW INT 0-30 DAY CANCEL RATE", "cancel-0-30", "cancel",
                  sales_team=_cxc.BY_SLUG[slug].team),
        BoxSource(partial(_cx.open_ws, cancel_tab), _cx.find_sections, "30-60",
                  "NEW INT 30-60 DAY CANCEL RATE", "cancel-30-60", "cancel"),
        BoxSource(partial(_ax.open_ws, slug), _ax.find_boxes, "0-30",
                  "0-30 DAY ONGOING ACTIVATION RATE", "activation-0-30", "activation"),
        BoxSource(partial(_ax.open_ws, slug), _ax.find_boxes, "30-60",
                  "30-60 DAY ONGOING ACTIVATION RATE", "activation-30-60", "activation"),
        BoxSource(partial(_bx.open_ws, slug), _bx.find_boxes, "abp",
                  "ABP % ONGOING REPORT", "abp", "abp"),
        BoxSource(partial(_bx.open_ws, slug), _bx.find_boxes, "6days",
                  "ONGOING 6+ DAYS SALES RATE", "six-days", "abp"),
        # Raf 11/26 — held in PREVIEW_KINDS until Eve's roll out.
        BoxSource(partial(_px.open_ws, slug), _px.find_boxes, "penetration",
                  "ONGOING PENETRATION RATE", "penetration", "penetration"),
    ]


def _nds_boxes(captain: str) -> List[BoxSource]:
    """The NDS activation boxes that go in the mail (20-29 / 30-60), one row per
    owner, built from 'NDS Activation Log' (nds_activation_rate.email_box).
    `captain` = the short name the log uses ('Khalil')."""
    from automations.nds_activation_rate import email_box as _nx

    find = _nx.finder(captain)
    return [BoxSource(_nx.open_log_ws, find, win,
                      f"ACTIVATION RATE, {win} DAYS (NEW/PORT)",
                      f"nds-act-{win}", "nds-activation")
            for win in EMAIL_NDS_WINDOWS]


# Eve 2026-12-09 (Colten wanted two windows): 10-19 stays on the tab and in
# the log (nds_activation_rate fills all three), the mail carries these two.
EMAIL_NDS_WINDOWS = ("20-29", "30-60")


# Rafael's reports do NOT share the fiber captains' workbooks — his whole report
# is its own Sheet (Eve, 2026-07-30), and the same six boxes are spread over
# FOUR separate tabs instead of the fiber layout's three shared ones. So he gets
# his own builder rather than a slug passed to _fiber_boxes.
RAFAEL_SHEET_ID = "1Xddk29xvB3LYp24KndVbijgTngUVSAuQ-r5tjh7uqO8"

RAFAEL_TABS = {
    "cancel":     "Captainship - Cancel Rate",      # both 0-30 and 30-60 boxes
    "activation": "Captainship - Activation Rate",  # both 0-30 and 30-60 boxes
    # ABP is his CAPTAINSHIP's, not his local office's (Eve, 2026-07-30). The
    # office tab was the wrong 145-person population for a captainship email —
    # right metric, wrong people. Eve split ABP and 6-days-out onto one tab
    # each so neither report has to live with the other's merged cells.
    "abp":        "Captainship - ABP",
    "six_days":   "Captainship - 6 days out",
}


def _raf_ws(tab: str):
    """Open one tab of Rafael's own workbook. Lazy for the same reason
    _fiber_boxes is lazy."""
    from automations.new_internet_churn import fill as _shared
    return _shared.open_by_key(RAFAEL_SHEET_ID).worksheet(tab)


def _rafael_boxes() -> List[BoxSource]:
    """Rafael's six metric boxes, across the four tabs of his own Sheet.

    The FINDERS are the fiber ones unchanged: his tabs carry the identical box
    shape, verified live 2026-07-30 (cancel and activation each return 0-30 and
    30-60; the ABP and 6-days tabs one box each). So this is a different address
    for the same structure, not a second renderer.

    ABP is his CAPTAINSHIP's, off 'Captainship - ABP' (Eve, 2026-07-30) — NOT
    'Local Office - New Internet ABP%' in the same workbook, which is a
    different report (automations.new_internet_abp, ~96 office reps against ~15
    ICD owners here) and must not be what this draft shows.

    Cancel / activation / 6-days-out use captainship_raf_metrics' finder rather
    than the fiber one: it reports the tab's LAYOUT (a %-only column or a
    %+units pair) alongside the rows, and these tabs have flipped between the
    two. ABP keeps the fiber finder, because captainship_abp_6days is what
    fills that tab."""
    from functools import partial
    from automations.captainship_abp_6days import fill as _bx
    from automations.captainship_raf_metrics import fill as _rx
    from automations.captainship_penetration import fill as _px

    # cache_key is per TAB: unlike the fiber layout, only the two cancel boxes
    # and the two activation boxes share a worksheet here.
    return [
        BoxSource(partial(_raf_ws, RAFAEL_TABS["cancel"]), _rx.find_boxes,
                  "0-30", "NEW INT 0-30 DAY CANCEL RATE", "cancel-0-30",
                  "raf-cancel", sales_team="Raf's Team"),
        BoxSource(partial(_raf_ws, RAFAEL_TABS["cancel"]), _rx.find_boxes,
                  "30-60", "NEW INT 30-60 DAY CANCEL RATE", "cancel-30-60",
                  "raf-cancel"),
        BoxSource(partial(_raf_ws, RAFAEL_TABS["activation"]), _rx.find_boxes,
                  "0-30", "0-30 DAY ONGOING ACTIVATION RATE", "activation-0-30",
                  "raf-activation"),
        BoxSource(partial(_raf_ws, RAFAEL_TABS["activation"]), _rx.find_boxes,
                  "30-60", "30-60 DAY ONGOING ACTIVATION RATE",
                  "activation-30-60", "raf-activation"),
        BoxSource(partial(_raf_ws, RAFAEL_TABS["abp"]), _bx.find_boxes, "abp",
                  "ABP % ONGOING REPORT", "abp", "raf-abp"),
        BoxSource(partial(_raf_ws, RAFAEL_TABS["six_days"]), _rx.find_boxes,
                  "6days", "ONGOING 6+ DAYS SALES RATE", "six-days",
                  "raf-six-days"),
        BoxSource(partial(_px.open_ws, "rafael"), _px.find_boxes,
                  "penetration", "ONGOING PENETRATION RATE", "penetration",
                  "raf-penetration"),
    ]


@dataclass(frozen=True)
class Captain:
    key: str                   # slug for --only + filenames
    display_name: str          # used in subject "<name>'s Captainship Report"
    flavor: str                # rafael | fiber | b2b | nds
    title_bg: str = "#EA903C"  # per-captain brand color (title-bar bg).
                               # Confirmed by Megan 2026-06-03 (verbal map;
                               # Sales Board banners were inconsistent).
    date_bg: str = ""          # optional: the 'Date' band + 'Captainship Avg'
    avg_bg: str = ""           # row of the churn/metric images. Blank = the
                               # standard orange/peach. Set for a captain whose
                               # whole mail follows her Org Sales Board palette
                               # (Dana, Eve 2026-12-08).
    title_fg: str = ""         # optional: title-bar TEXT color. Blank = black
                               # or white, whichever reads on title_bg (Jamis'
                               # gold letters, Eve 2026-12-14).
    to: str = ""               # FALLBACK recipient(s), comma-separated. The
                               # live list is the 'Captainship - <Name>'
                               # contact group (see .recipients() / distro.py);
                               # this is what gets used if that group is
                               # missing or unreadable. Blank = --send skips
                               # this captain.
                               #
                               # This exists because a human must NOT open
                               # these drafts in Gmail to send them. Proven
                               # 2026-07-27: opening a draft makes Gmail's
                               # compose rewrite pull the inline images out of
                               # the message, and what then goes out has no
                               # image parts at all — the recipient gets body
                               # text and broken icons. The SAME message sent
                               # straight through the API arrives intact.
                               # So the address lives here, not in Gmail's
                               # "To" box.
    churn: List[ChurnSource] = field(default_factory=list)
    boxes: List[BoxSource] = field(default_factory=list)
    # Section kinds this ONE captain never gets, on top of the flavor's list
    # (e.g. Atef's knocks: no Office Access on the reporting login and nobody
    # asked for it — Eve 2026-10-19). Dropped in `sections`, so the capture,
    # the body, the intro bullets and the PDF attachments all skip them.
    skip_kinds: frozenset = frozenset()
    # The opposite: kinds still held for the flavor in PREVIEW_KINDS that this
    # ONE captain already gets (Jamis' knocks, Eve 2026-12-14).
    live_kinds: frozenset = frozenset()

    def band_kwargs(self) -> dict:
        """Render kwargs for the optional per-captain 'Date' band / avg row
        colors; {} keeps every renderer's standard palette."""
        kw = {}
        if self.date_bg:
            kw["section_hdr_bg"] = self.date_bg
        if self.avg_bg:
            kw["office_avg_bg"] = self.avg_bg
        return kw

    def recipients(self, *, logfn=print) -> str:
        """The LIVE To header: this captain's Gmail contact group, expanded at
        send time, so Eve manages the list from Contacts instead of from code.
        Falls back to `to` (the hardcoded list below) with a loud warning when
        the group is missing or unreadable — see distro.py for the why."""
        from automations.captainship_drafts import distro
        return distro.to_header(self.key, logfn=logfn)

    @property
    def intro(self) -> Tuple[str, List[str]]:
        return _INTRO[self.flavor]

    @property
    def sections(self) -> List[Tuple[str, str]]:
        """[(heading, kind), ...] in body order — the intro item text as the
        section heading, zipped with SECTION_KINDS for this flavor. EVERY
        declared section, day-agnostic — the capture/build paths go through
        sections_on(today) instead, so day-gated sections drop cleanly.

        Minus PREVIEW_KINDS unless the run asked for previews — HERE, not only
        in sections_on, because the weekly-PDF attachment (run.py,
        reply_attachment, weekly_pdf_slack) decides off this list: a preview
        capture leaves PNGs on disk, and without this the next scheduled draft
        would attach them to the real email."""
        _, items = _INTRO[self.flavor]
        held = (set() if previews_on()
                else PREVIEW_KINDS.get(self.flavor, set()) - self.live_kinds)
        return [(h, k) for h, k in zip(items, SECTION_KINDS[self.flavor])
                if k not in held and k not in self.skip_kinds]

    def boxes_shown(self, today: Optional[dt.date] = None) -> List["BoxSource"]:
        """The boxes whose 'box:<slot>' section actually runs (on `today`, or
        on any day when None). A box held in PREVIEW_KINDS or skip_kinds is
        neither rendered nor waited for — readiness must not hold the whole
        draft for a tab nobody sees yet."""
        kinds = {k for _, k in (self.sections_on(today) if today
                                else self.sections)}
        return [b for b in (self.boxes or []) if f"box:{b.slot}" in kinds]

    def sections_on(self, today: dt.date) -> List[Tuple[str, str]]:
        """The sections that actually RUN on `today` — `sections` minus any
        kind SECTION_DAYS gates off this weekday. Both run.py (capture) and
        email_build (numbered headings + intro bullets) resolve through this,
        so on an off day a gated section leaves no trace at all: no heading,
        no pending note, no intro line — and the numbering closes the gap."""
        return [(h, k) for h, k in self.sections if kind_runs_on(k, today)]

    def body_sections_on(self, today: dt.date) -> List[Tuple[str, str]]:
        """The sections the EMAIL BODY shows on `today` — sections_on minus the
        attachment-only kinds. email_build numbers headings and intro bullets
        off this, so a kind that moved to an attachment leaves no heading, no
        bullet and no gap in the numbering; the capture and the PDF builders
        keep reading sections_on and are untouched."""
        return [(h, k) for h, k in self.sections_on(today)
                if k not in ATTACHMENT_ONLY_KINDS]


# Who each captain's report goes to (Eve, 2026-07-27 — copied from the
# distribution list she used to pick by hand in Gmail). These are real people:
# `run.py --send` mails every address here, so treat an edit as a real change
# to who receives the report. Kept as lists (one address per line) purely so a
# diff shows exactly who was added or removed.
RECIPIENTS: dict = {
    "rafael": [
        "andrew.sanborn07@gmail.com", "Ayakhafaji02@gmail.com",
        # OUT 2026-08-19, two-week zero rule: Benjamin Burden
        # (Benjaminburden02@gmail.com — the group carried his gmail, not the
        # bgsu.edu this list used to have) and Edgar Muniz II
        # (edgarmuniz2020@icloud.com, "Edgar Munoz II" in Contacts). Both came
        # off the Org Sales Board the same day. NOTE this group is SHARED with
        # the Org Sales Board email (GROUPS docstring), so the removal takes
        # them off that mail too — correct here, since neither has a board row
        # left anywhere.
        "codycannon1993@gmail.com",
        "cywadeambient@gmail.com", "dylanjtwaddle@gmail.com",
        "m.hammad.malikk@gmail.com",
        "haythamnagi1@gmail.com", "doverjacob94@gmail.com",
        "Loganjoseph81@yahoo.com", "Palace.kash@gmail.com",
        "maudmiller4@gmail.com", "Zenithzenith2099@gmail.com",
        "niitagoe4@gmail.com", "raffi127@gmail.com",
        "rashadreed715@gmail.com", "salikmallick6@gmail.com",
        # IN 2026-10-27 (Eve): Omar Mohamad (Kalkan, 24153, promoted out of
        # Salik/Hammad) joins Raf's captainship. Live group updated same day.
        "oomohamad98@gmail.com",
        # IN 2026-11-24 (Raf mail "add him to my captainship report", Eve OK):
        # Hasan Salame (Ascend Elite, ATT Fiber, promoted out of Haytham).
        "hsalame1124@gmail.com",
        # IN 2026-12-01 (Eve, sobre el gate de Lucy "new in the Raf
        # captainship"): Vincent Dodson (ATT Fiber, 24290 "Vincent's Funnel").
        # Agregado primero al grupo VIVO; aca para que seed_groups no lo saque.
        "vincentroisdodsonjr@gmail.com",
        # OUT 2026-08-20 (Eve): Steve McElwee (mcelwee.steve95@gmail.com) is not
        # in Rafael's captainship. Off the board, off his six metrics tabs and
        # off the live "Raf's Captain Team" group the same day — and since that
        # group is SHARED with the Org Sales Board email, off that mail too. He
        # keeps "ATT Fiber Owners": still an ATT fiber ICD, just not Raf's.
        "trang.lecanavan@gmail.com",
        "kesslerzadrian@gmail.com",
        # IN 2026-09-01 (Eve): Chan Park recibe tambien las capitanias de
        # Raf y de Wayne, no solo la suya. Agregado primero al grupo VIVO
        # (apply_adds, aditivo) y despues aca, para que seed_groups no lo
        # marque para SACAR — el caso de Juan Botero el 2026-08-28.
        "parkwchan19@gmail.com",
        # OUT 2026-10-05 (Eve): Nuri Burgos (nuri@22select.com) se paso a la
        # capitania de CHAN (mail de Chan Park "Adding to my captainship
        # report"). Sale de aca y del grupo VIVO; ahora esta en "chan".
        # IN 2026-09-24 (Rafael, mail "daily knocks"; Eve lo confirmo):
        # Shealey Miller (maneja la 23858 de Angel Padilla) y Angel reciben
        # este reporte, donde van los knocks de Shealey (EXTRA_KNOCK_OWNERS).
        # Agregados primero al grupo VIVO; aca para que seed_groups no los saque.
        "miller10xbusiness@gmail.com", "padilla10x2001@gmail.com",
    ],
    "wayne": [
        "iraffi127@icloud.com",
        "Turzynskialex@yahoo.com", "ascottburris@gmail.com",
        "resoundinc@gmail.com", "dylanjtwaddle@gmail.com",
        "maudmiller4@gmail.com",
        "alistacquisition@gmail.com", "raffi127@gmail.com",
        # OUT 2026-12-08: Steven Sykes, two-week zero rule (distro_remove).
        "elitestrategicsolutions@gmail.com",
        # IN 2026-09-01 (Eve): Chan Park recibe tambien las capitanias de
        # Raf y de Wayne, no solo la suya. Agregado primero al grupo VIVO
        # (apply_adds, aditivo) y despues aca, para que seed_groups no lo
        # marque para SACAR — el caso de Juan Botero el 2026-08-28.
        "parkwchan19@gmail.com",
        # BACK IN 2026-12-21 (Wayne por mail: "add Eli out of Little Rock"):
        # Elijah Armstrong, mercado Little Rock. Habia salido el 2026-10-09.
        "armstronge719@gmail.com",
        # IN 2026-12-21 (Eve OK): Aiye Afariogun, en Wayne's Team de Tableau;
        # filas del board desde el ✅ del 2026-12-19.
        "aiye.afariogun.b@gmail.com",
    ],
    "starr": [
        "iraffi127@icloud.com",
        "adreyb15@gmail.com", "dylanjtwaddle@gmail.com",
        # OUT 2026-12-18 (Eve): JC Pascual, oficina 22976 cerrada (distro_remove).
        "maudmiller4@gmail.com", "milly.vinceremarketing@gmail.com",
        # OUT 2026-11-05 (Starr, respondiendo su Captainship Report 11/4:
        # "remove Juan and add Miguel"): Juan Botero Berrio
        # (juanbotero0120@gmail.com) sale de la capitania de Starr — del grupo
        # VIVO, de las 6 tablas de Starr del Org Sales Board y pin en
        # captainship_pins. Sigue siendo ICD de ATT fiber (oficina 23703).
        # IN 2026-11-05 (Starr, mismo mail): Miguel Zaragoza (oficina 24145,
        # Nobilis Marketing Group, salio del equipo de Starr). Agregado primero
        # al grupo VIVO; aca para que seed_groups no lo saque.
        "nobilismarketinggroup@gmail.com",
        # IN 2026-12-11 (Rafael, respondiendo el Captainship Report 12/8 de
        # Starr: "Can we add Jean to these emails?"): Jean, promocion nueva
        # bajo Oren, se esta incorporando y va a vender en su codigo.
        # Agregado al grupo VIVO y aca, para que seed_groups no lo saque.
        "jeangood003@gmail.com",
        "nataliagwarda@gmail.com", "omniamanagementinc@gmail.com",
        "raffi127@gmail.com", "starr.novamanagement@gmail.com",
        # OUT 2026-08-25, two-week zero rule: William Sassenberg
        # (William@optimabusinessmgmt.com) — 0 in both of Starr's boxes
        # for WE 08.23 and WE 08.16.
    ],
    "chan": [
        "carissang46@gmail.com", "parkwchan19@gmail.com",
        "coel.g.reif@gmail.com", "dylanjtwaddle@gmail.com",
        # David Pancoast agregado el 2026-10-22 (Eve): su board de knocks
        # de Quantum Fiber va en el mail de Chan (b92ffce9).
        "pancoast10xbusiness@gmail.com",
        # Eric Martinez (ericdmartinez222@gmail.com) sacado el 2026-09-10:
        # su oficina 20721 (Spartan Capital, Inc) cerró (Megan, "is shut
        # down"). Mismo caso que Kimberly Rodríguez el 2026-09-09 — tiene
        # que salir del CÓDIGO además del grupo de Contactos, porque
        # seed_groups.py reconstruye el grupo desde esta lista. Esto saca
        # SÓLO el correo; los reportes se tratan aparte.
        # Kimberly Rodriguez (kimberlyatt458@gmail.com) sacada el
        # 2026-09-09: su oficina 23576 cerró (Eve, "she is shut down").
        # Tiene que salir del CÓDIGO además del grupo de Contactos —
        # seed_groups.py reconstruye el grupo desde esta lista, así que
        # dejarla acá la repone en el próximo envío. Sigue en los
        # reportes a propósito hasta que Eve pida la baja o cumpla las
        # dos semanas en cero; esto saca SÓLO el correo.
        "marcial.enrique@yahoo.com", "maudmiller4@gmail.com",
        "nweldon0130@gmail.com", "raffi127@gmail.com",
        # OUT 2026-12-10 (Sahil por mail; Eve "si, sacalo"): Sam Park
        # (samjpark1497@gmail.com) pasa a la capitania de SAHIL. Sale de aca
        # y del grupo VIVO de Chan; ahora esta en "sahil".
        # Jay ("Ja") Mosley (jamosleybiz@gmail.com) sacado el 2026-10-23: su
        # oficina 23882 (Envision Collective) cerró (Eve) — 0 ventas WE 10.11 /
        # 10.18 y se fue el Office Access de ownerville. Sale también del
        # board y del grupo de Contactos; acá para que seed_groups no lo reponga.
        # IN 2026-09-24 (Rafael, mail "daily knocks"; Eve lo confirmo):
        # Shealey Miller (maneja la 23858 de Angel Padilla) y Angel reciben
        # este reporte, donde van los knocks de Shealey (EXTRA_KNOCK_OWNERS).
        # Agregados primero al grupo VIVO; aca para que seed_groups no los saque.
        "miller10xbusiness@gmail.com", "padilla10x2001@gmail.com",
        # IN 2026-10-05 (Eve): Nuri Burgos (22 Select Inc, 20593) se paso de
        # Raf a la capitania de Chan — filas en las 6 tablas de Chan del Org
        # Sales Board, asi que sus knocks salen del roster. Agregada primero
        # al grupo VIVO; aca para que seed_groups no la saque.
        "nuri@22select.com",
        # IN 2026-12-01 (Chan Park, mail del 11/30 al correo de la capitania;
        # Eve lo paso): Jaden Prevost, owner nuevo (ownerville 24313), recibe
        # este reporte por sus knocks + daily knocks history. SOLO knocks
        # (EXTRA_KNOCK_OWNERS), no esta en el bloque de Chan del Org SB.
        "jaden.m.prevost@gmail.com",
    ],
    "tony": [
        # OUT 2026-09-15 (Eve): kcireus@ — Kobe Cireus sale de la capitania de
        # Tony. Salio del grupo vivo "Tony's Captainship" el mismo dia.
        "kingslegacyconsultants@gmail.com",
        "dmarilongmire7@gmail.com", "dylanjtwaddle@gmail.com",
        # OUT 2026-11-30 (Tony): clearviewc.inc@ — Jay Turnage, doing Spectrum.
        # IN 2026-11-30 (Tony/Eve): skandertouati77@ — Alex Touati, back from Pat.
        "orbitc2025@gmail.com", "skandertouati77@gmail.com",
        "maudmiller4@gmail.com",
        "raffi127@gmail.com",
        "tonycv1920@gmail.com",
    ],
    "sahil": [
        # Jeremiah Minor removed 2026-07-30 — Eve took him out of the
        # "Sahil's Captainship" group on purpose; the fallback must not
        # put him back.
        #
        # andre082702@ added 2026-08-18: it was already in the group and had been
        # receiving the report; only this backup was behind. Synced FROM the
        # group, which is the safe direction — it can't revive anyone removed on
        # purpose (see Jeremiah above).
        #
        # Brian Tran (ttran.brian@gmail.com) sacado el 2026-10-29: su oficina
        # 23082 (Sky Nova) cerro — Raf: "He shut down! Marcellus moved to
        # Cleveland and is taking over." Sale tambien del grupo de Contactos;
        # aca para que seed_groups no lo reponga.
        #
        # Andre Burton (andre082702@gmail.com) sacado el 2026-12-09: oficina 22041 (Kaizen Solutions) cerrada — Eve 2026-12-09: "andre burton cerro, apagalo for good".
        # Sale tambien del grupo de Contactos; aca para que seed_groups no lo reponga.
        "dylanjtwaddle@gmail.com",
        "marcellusbutlerjr@gmail.com",
        "maudmiller4@gmail.com", "raffi127@gmail.com",
        "multani.business@gmail.com",
        # IN 2026-12-10 (Sahil, mail "sam park (jihun park) was added to my
        # captainship"; Eve OK): Sam Park (21805), viene de Chan. Agregado
        # primero al grupo VIVO; aca para que seed_groups no lo saque.
        "samjpark1497@gmail.com",
    ],
    "carlos": [
        # Ethan McKendree removed 2026-08-10 — Eve took him out of the "Carlos'
        # Captain Team" group by hand and seed_groups.py, which REBUILDS that
        # group from this list, put him straight back. Same story as Jeremiah
        # Minor below. Note this group is SHARED (distro.GROUPS): being on it
        # also mailed him the Org Sales Board email and the Override Bulletin.
        #
        # Re-synced to the group 2026-08-18, when Atef's captainship split off:
        # OUT atefchoudhury349@ and sabrinaalicea2021@ (they went with Atef) and
        # smgroupjoe@ (Joe Eckhart, off the captainship); IN jackieleroyatt@.
        # The group had already been edited — this is the backup catching up, and
        # a stale backup is exactly what hid the Khalil typo.
        # OUT 2026-09-08: Gary Whitaker II (wgary.att@) — regla de dos semanas,
        # fuera de la capitanía de Carlos y del grupo vivo el mismo día. Tiene
        # que salir de ACÁ también: seed_groups.py reconstruye el grupo desde
        # esta lista y lo repondría, igual que pasó con Ethan McKendree.
        "CarlosHidalgo349@gmail.com",
        "georgehipolito2@gmail.com", "jamisgaray18@gmail.com",
        "jackieleroyatt@gmail.com", "jeffcstarr@gmail.com",
        "joeyrmz2002@gmail.com", "justinryanwood.93@gmail.com",
        "kinseyguenther@gmail.com",
        "maudmiller4@gmail.com", "murphjjm@gmail.com",
        "raffi127@gmail.com", "vincentsmith24.att@gmail.com",
    ],
    "eveliz": [
        # OUT 2026-08-24 (Eve): lizetteruiz0510@ — Lizette Ruiz is not on
        # Eveliz's captainship, whatever Tableau's B2B captain filter says
        # (pinned in shared/captainship_pins.NOT_ON_TEAM under "Eveliz"). Taken
        # out of the live "Eveliz's Captainship" group the same day; it has to
        # leave this list too or seed_groups.py puts her straight back. That
        # group is NOT shared with the Org Sales Board mail, and she stays on
        # "Alphalete Org Owners" — she is still an ICD of the org.
        "themillenders@gmail.com", "evelizroca.ssm@gmail.com",
        "gregoryahalstead@gmail.com",
        "maudmiller4@gmail.com", "raffi127@gmail.com",
        "shalonda@dime-llc.com", "valeriatristan.amg@gmail.com",
        # IN 2026-09-16 (Eve): Nickolas Oramas-Pereira joins Eveliz's distro
        # (added to the live "Eveliz's Captainship" group the same day). Has to
        # be here too or seed_groups takes him back out.
        "nickopereira98@gmail.com",
    ],
    "luis": [
        # OUT 2026-09-15 (Eve): maxpowell145@ — Max Powell, two-week zero rule
        # (B2B - All Units en 0 WE 09.13 / 09.06). Salio del grupo vivo
        # "Luis' Captainship" el mismo dia; si queda aca seed_groups lo repone.
        "albert.rubio1228@gmail.com", "CarlosHidalgo349@gmail.com",
        # OUT 2026-10-01: aventus.marketinginc@ (Cruz Venegas) — paso a la
        # capitania de Luke; Eve lo saco del grupo "Luis' Captainship".
        "dylanjtwaddle@gmail.com",
        "harman100703@gmail.com", "lusalazar619@gmail.com",
        "maudmiller4@gmail.com",
        "mihir.vadlamani@gmail.com", "raffi127@gmail.com",
        # OUT 2026-11-03 (Eve): rob.diamondbiz@ — Roberto Rodriguez, two-week zero
        # rule (B2B - All Units en 0 WE 11.01 / 10.25). Salio del grupo vivo
        # "Luis' Captainship" el mismo dia; si queda aca seed_groups lo repone.
    ],
    # FALLBACK ONLY — the live list is the "Atef's Captainship" Contacts group
    # (distro.GROUPS). Snapshot of that group on 2026-08-18, the day his
    # captainship split off Carlos' — Dhey Patel included, added by Eve that
    # same afternoon and picked up with no code change, which is the point.
    "atef": [
        "atefchoudhury349@gmail.com", "CarlosHidalgo349@gmail.com",
        # OUT 2026-10-20 (Eve): Dhey Patel (pateldhyeyb@gmail.com) sale de la
        # capitania de Atef — Tableau lo pone en Blake's Team y sus filas
        # salieron de la caja de Atef en el Org Sales Board el mismo dia
        # (new_owners/captain_gate EXCLUDE). Salio tambien del grupo vivo
        # "Atef's Captainship": seed_groups rehace el grupo desde aca.
        "maudmiller4@gmail.com",
        "raffi127@gmail.com", "sabrinaalicea2021@gmail.com",
    ],
    "khalil": [
        "CarlosHidalgo349@gmail.com",
        "dylanjtwaddle@gmail.com", "isaiah.revelle@gmail.com",
        # 2026-07-30: was "KhalilImmansour@..." — an extra capital I that made
        # every scheduled send bounce 550 5.1.1 while a hand-resend (Gmail
        # autocompletes the contact) went through. Real address, as it appears
        # on the Org Sales Board / Bulletin distro: Khalilmmansour (two m's).
        "n.lucio326@gmail.com", "Khalilmmansour@gmail.com",
        "maudmiller4@gmail.com", "maxamed.hersi6292@gmail.com",
        "raffi127@gmail.com", "zaid.m.arabiyat@gmail.com",
    ],
    "colten": [
        "coltenwrightsc@gmail.com", "dylanjtwaddle@gmail.com",
        # OUT 2026-08-31 (Eve): Fernando Munoz (fernandomunoz710@icloud.com)
        # comes off Colten's captainship. Third of the same shape after Milan
        # y Marcos: sus filas del board y sus filas de
        # 'Churn - Colten Wright (NDS)' se fueron el mismo dia y Tableau queda
        # pinneado en shared/captainship_pins bajo "Colten". Tiene que salir de
        # ESTA lista Y del grupo vivo "Colten's Captainship" — seed_groups
        # REHACE el grupo desde aca, asi que un nombre que queda en el codigo
        # vuelve a entrar solo.
        "georgedelgadod2d@gmail.com",
        "josevelasquezlsm@gmail.com",
        "josephdelgadosc@gmail.com", "coastalcreativeconcepts@yahoo.com",
        # OUT 2026-10-07 (Colten, por mail "Can we remove Kyle Campas from this
        # moving forward?"): Kyle Campas (campas.kyle@gmail.com) sale del
        # reporte de la capitania de Colten. Sale de aca Y del grupo vivo
        # "Colten's Captainship" — seed_groups rehace el grupo desde esta lista.
        # OUT 2026-12-22 (Eve): lajaviusbrown@ — Lj Brown, two-week zero rule
        # (ATT NDS - All Units en 0 WE 12.20 / 12.13). Sale tambien del grupo
        # vivo "Colten's Captainship"; si queda aca seed_groups lo repone.
        "logan.waite24@gmail.com",
        # OUT 2026-08-27 (Eve): Marcos Barbosa (marcosbarbosa.entrepeneur@gmail.com)
        # comes off Colten's captainship — and out from under Colten's org in the
        # bulletins the same day. His three board rows, his four rows on
        # 'Churn - Colten Wright (NDS)' and his 'Lucy Org Tree' / 'Org Tree'
        # entries all went with it, and Tableau is pinned in
        # shared/captainship_pins under "Colten". Same reason as Milan below: he
        # must leave this list AND the live "Colten's Captainship" group, because
        # seed_groups REBUILDS that group from here.
        # OUT 2026-08-21 (Eve): Milan Godbolt (arisesolutions.milan@gmail.com)
        # comes off Colten's captainship. His three board rows went the same
        # day and Tableau is pinned in shared/captainship_pins under "Colten".
        # He must leave this list AND the live "Colten's Captainship" group —
        # seed_groups REBUILDS that group from here, so a name left in code
        # walks back in (the Jeremiah Minor pattern).
        "maudmiller4@gmail.com",
        "nickopereira98@gmail.com", "dubalenoah@gmail.com",
        "raffi127@gmail.com",
        # 2026-09-11 (Eve): Taylor Nickerson's correct address. Was
        # taylor.4597@gmail.com; the contact in "Colten's Captainship" was fixed
        # the same day.
        "legacy.mgmtteam@gmail.com",
        # IN 2026-09-15 (Eve): Samuel Acay entra a la capitania de Colten (ATT
        # NDS, primera venta 9/14). Va aca Y en el grupo vivo "Colten's
        # Captainship" — seed_groups rehace el grupo desde esta lista.
        "samuelacay0628@gmail.com",
        # IN 2026-12-23 (Colten, por mail; Maud se lo paso a Eve): Alysa Hope
        # recibe el reporte de la capitania de Colten. Va aca Y en el grupo vivo
        # "Colten's Captainship" — seed_groups rehace el grupo desde esta lista.
        "alysahope04@gmail.com",
    ],
    "jairo": [
        "coltenwrightsc@gmail.com", "drewtepp2735@gmail.com",
        "dylanjtwaddle@gmail.com", "fm.peakmanagementinc@gmail.com",
        "frankmatos1128@gmail.com",
        # OUT 2026-11-25 (Jairo, por mail "can we remove Isaac Amish"): Isaac
        # Amissah (amissolutions7@) sale de la capitania. Sale tambien del
        # grupo vivo "Jairo's Captainship" (distro_remove.REMOVALS).
        # IN 2026-08-28 (Eve): Abdallah Ghousheh entra a la capitania de Jairo.
        # Eve ya lo habia agregado A MANO al grupo vivo "Jairo's Captainship",
        # y sin esta linea el alta no sobrevive: seed_groups REHACE el grupo
        # desde esta lista, asi que lo marcaba para SACAR (verificado con
        # `seed_groups --dry-run --only jairo` el mismo dia). Es la contracara
        # exacta del caso Milan/Marcos en la lista de Colten, y la razon por la
        # que un alta o una baja tienen que estar en los DOS lados.
        "ghoushehbusiness@gmail.com",
        # IN 2026-09-14 (Eve): Fernando Munoz entra a la capitania de Jairo (salio
        # de la de Colten el 2026-08-31). Mismo caso que Abdallah arriba: va aca
        # Y en el grupo vivo "Jairo's Captainship", o seed_groups lo saca.
        "fernandomunoz710@icloud.com",
        "jairoruizpmg@gmail.com", "ferminjustin71@gmail.com",
        "maudmiller4@gmail.com", "nickopereira98@gmail.com",
        "raffi127@gmail.com",
    ],
}


# Eve va en TODAS las listas, sin excepcion (Eve, 2026-08-28). Se aplica en un
# bucle y no pegando la direccion trece veces a mano, porque el modo de falla
# es justamente el olvido: estaba en los TRECE grupos vivos de Contacts y en
# NINGUNA lista de codigo, asi que `seed_groups --dry-run` la marcaba para
# SACAR de todos (verificado ese dia). Un capitan nuevo agregado manana hereda
# esto solo; una linea literal por lista se olvida en el proximo alta.
#
# Ojo con lo que esto NO es: el envio expande el GRUPO VIVO de Contacts
# (distro.recipients_for), asi que esto no cambia quien recibe hoy — arregla
# las dos cosas que dependen del codigo, el fallback cuando el grupo no se
# puede leer y lo que seed_groups escribe de vuelta en el grupo.
ALWAYS = "eve@alphaletemarketing.com"
# Pat y Jess. Del 2026-09-04 al 2026-09-07 NO tenian grupo de Contacts a
# proposito y esta lista era la distribucion entera: Eve queria que fueran solo
# a Rafael y a ella mientras se miraba que el reporte se viera bien ("por ahora
# solo lo vamos a mandar a eve y rafael, porque estamos probando").
#
# 2026-09-07 (Eve): "arma los grupos de contactos". Ya existen
# "Pat's Captainship" (17) y "Jess's Captainship" (8), sembrados con el roster
# del Org Sales Board cruzado contra Contactos + Rafael y Eve, igual que los
# otros doce grupos. O sea que esto volvio a ser lo que es en el resto de los
# capitanes: EL FALLBACK, para cuando el grupo no se puede leer, y lo que
# seed_groups escribe de vuelta. La lista viva es el grupo.
#
# Evelyn es Eve — en Contactos figura como "Eve Sobrino
# <eve@alphaletemarketing.com>", la misma identidad con la que postea en Slack
# desde Windows — asi que ALWAYS la agrega abajo y no se repite aca.
#
# Y PASAN POR EL GATE como los otros doce (Eve, 2026-09-07): "no pueden
# enviarse sin ser revisados todos los dias, aplican las mismas reglas que para
# los otros, solo sabados y domingos se envian solos". La entrada
# `captainship_fiber4_send` (--allow-unreviewed) salio del orquestador ese dia.
RECIPIENTS["pat"] = [
    "raffi127@gmail.com",
    "pthomp2133@gmail.com",          # Pat Thompson (ficha: "Patrick Thompson")
    "hasanilynch17@gmail.com",       # Hasani Lynch
    "youngjohnrichard@gmail.com",    # John Richard Young
    "christopher.marzullo@gmail.com",  # Chris Marzullo (ficha: "Christopher")
    "kasapidisstergios@gmail.com",   # Stergios Kasapidis
    "gperez3rd@yahoo.com",           # Gabe Perez
    "aeldredge90@gmail.com",         # Austin Eldredge
    "ericzech23@gmail.com",          # Eric Zech
    # OUT 2026-11-30: skandertouati77@ — Alex Touati vuelve a Tony.
    "tre.mitchell60@gmail.com",      # Tre Mitchell
    "bill@zenithmgmtinc.com",        # Bill Fischer
    # OUT 2026-12-16 (Eve): f.castillo0021@ — Francisco Castillo, two-week zero
    # rule (las dos cajas Fiber de Pat en 0 WE 12.13 / 12.06). Sale tambien del
    # grupo vivo "Pat's Captainship"; si queda aca seed_groups lo repone.
    # OUT 2026-12-29 (Eve): npgilbert00@ — Nigel Gilbert, two-week zero rule
    # (las dos cajas Fiber de Pat en 0 WE 12.27 / 12.20). Ver distro_remove.
    "jarredhill1906@gmail.com",      # Jarred Hill
    # OUT 2026-09-08: Roberto Luconi (rluconi17@) — regla de dos semanas, fuera
    # de las dos cajas fiber de Pat y del grupo vivo "Pat's Captainship" el mismo
    # dia. Sale de aca tambien porque seed_groups reconstruye el grupo desde esta
    # lista. Su ficha sigue en "ATT Fiber Owners" a proposito.
    # Reciben TODAS las capitanias, no solo esta (Eve, 2026-09-07).
    "dylanjtwaddle@gmail.com",       # Dylan Twaddle
    "maudmiller4@gmail.com",         # Maud Miller
    # OUT 2026-09-07: Jesus Hawthorne — fuera de la capitania de Pat y de todas
    # las listas de distribucion desde el 2026-08-24. No tiene direccion aca.
]
RECIPIENTS["jess"] = [
    "raffi127@gmail.com",
    "jlieberman5m@gmail.com",        # Jess Lieberman (ficha: "Jessica")
    "osvaldocenteno101@gmail.com",   # Ozzy Centeno (ficha: "Osvaldo")
    "sebbogutierrez@gmail.com",      # Sebastian Gutierrez
    "jenniferfigueroa55@gmail.com",  # Jennifer Figueroa
    "mercel.management@gmail.com",   # Mercy Ohiokhai
    "sheree0795@gmail.com",          # Sheree Rodriguez
    # Reciben TODAS las capitanias, no solo esta (Eve, 2026-09-07).
    "dylanjtwaddle@gmail.com",       # Dylan Twaddle
    "maudmiller4@gmail.com",         # Maud Miller
    # OUT 2026-09-07: Angel Arias y Mary Maya — fuera de la capitania de Jess.
]
# Luke Baldwin, 2026-10-01 (Carlos lo pidio por mail). FALLBACK: el vivo es el
# grupo "Luke's Captainship" (distro.GROUPS). Arranca con Luke + los que reciben
# las capitanias B2B; los owners de su equipo entran cuando exista su caja en el
# Org Sales Board.
# Blake Welle, 2026-11-03 (Rafael por mail, "He's on the B2B program"). FALLBACK:
# el vivo es el grupo "Blake's Captainship" (distro.GROUPS). Elijah Golston va
# por su empresa: "Pac North Best Marketing, Inc" en Gmail y en Tableau. Aaron,
# Alex Censi, Derrick, Mamadou y Ben salen de la direccion, sin nombre al lado.
RECIPIENTS["blake"] = [
    "blakew.mobility@gmail.com",        # Blake Welle
    "elldeemusic@gmail.com",            # Ellen Dent
    "pacnorthbestinc@gmail.com",        # Elijah Golston
    # OUT 2026-11-24 (Blake, por mail): Alex Roberts (robertsalexc14@) sale de
    # su capitania y de estos mails. Salio tambien del grupo vivo.
    "luna.leung@gmail.com",             # Luna Leung
    "amanip.business@gmail.com",        # Amani Pittman
    "aaroncorso.mobility@gmail.com",    # Aaron Corso
    "lusalazar619@gmail.com",           # Luis Salazar
    "jackieleroyatt@gmail.com",         # Jackie LeRoy
    "alexvcensi@gmail.com",             # Alex Censi
    "nicolaslujan17@icloud.com",        # Nicolas Lujan
    # OUT 2026-12-16 (Eve): derrick.marble@ — Derrick Marble, two-week zero rule
    # (B2B - All Units de Blake en 0 WE 12.13 / 12.06). Sale tambien del grupo
    # vivo "Blake's Captainship"; si queda aca seed_groups lo repone.
    "mdiallo.mobility@gmail.com",       # Mamadou Diallo
    "rudyochoa1992@gmail.com",          # Rudy Ochoa, 2026-12-18 (Eve)
    # OUT 2026-12-14 (Eve): Jamis Garay y Ben Krownbell pasan a la capitania
    # nueva de Jamis (RECIPIENTS["jamis"]). Salieron tambien del grupo vivo.
    "CarlosHidalgo349@gmail.com",
    "dylanjtwaddle@gmail.com",
    "maudmiller4@gmail.com",
    "raffi127@gmail.com",
]
# Dana Iverson, 2026-12-08 (Rafael by mail: "She's an NDS captain, can we get
# one made and emailed to her"). PREVIEW: the real list comes from Eve (she is
# waiting on the captainship's emails). Until then only Rafael, so nothing can
# reach Dana's people by accident. Roll out = real list here AND the live
# Contacts group "Dana's Captainship" (distro.GROUPS), then move her Captain
# from PREVIEW_CAPTAINS into CAPTAINS and "dana" onto the NDS line of _GROUPS.
RECIPIENTS["dana"] = [
    # Eve 2026-12-08: her 7 owners (Mckinley + Jayden confirmed by Maud) +
    # the NDS leaders every NDS list carries. Kyle Campas = Dana (Eve
    # 2026-12-09: "deja a kyle en dana"). Same list as the live Contacts group
    # "Dana's Captainship".
    # OUT 2026-12-09 (Eve): Kyle Campas (campas.kyle@gmail.com) cerro su
    # oficina — sale de la capitania de Dana. Fuera tambien del grupo vivo
    # (distro_remove) y pinneado en shared/captainship_pins bajo "Dana".
    "danamiverson@gmail.com",                 # Dana Iverson
    "davidrobinson.businessmgmt@gmail.com",   # David Robinson
    "mckinleyharris333@gmail.com",            # Mckinley Harris
    "orlando24work@gmail.com",                # Orlando Cantu
    "lewisjayden289@gmail.com",               # Jayden Lewis
    "mcelwee.steve95@gmail.com",              # Steve McElwee
    "dylanjtwaddle@gmail.com",
    "maudmiller4@gmail.com",
    "eve@alphaletemarketing.com",
    "raffi127@gmail.com",
]

# Jamis Garay, 2026-12-14 (Eve): capitan B2B nuevo, sale de la capitania de
# Blake con Ben; Darius Sessions es nuevo. FALLBACK: el vivo es el grupo
# "Jamis' Captainship" (distro.GROUPS). Mismos lideres que la lista de Blake.
RECIPIENTS["jamis"] = [
    "jamisgaray18@gmail.com",           # Jamis Garay
    "dariussessions@gmail.com",         # Darius Sessions (oficina 22813)
    "krownbellbenjamin@gmail.com",      # Ben Krownbell (oficina 23997)
    "CarlosHidalgo349@gmail.com",
    "dylanjtwaddle@gmail.com",
    "maudmiller4@gmail.com",
    "eve@alphaletemarketing.com",
    "raffi127@gmail.com",
]

RECIPIENTS["luke"] = [
    # Copia del grupo vivo el 2026-10-01 (lo armo Eve).
    "takeoffenterprisesinc@gmail.com",  # Luke Baldwin
    # Adrian Sarabia fuera 2026-11-11: rebotaba y Luke pidio sacarlo.
    "aventus.marketinginc@gmail.com",   # Cruz Venegas (viene de Luis)
    "dpisikian@gmail.com",              # David Pisikian
    "CarlosHidalgo349@gmail.com",
    "dylanjtwaddle@gmail.com",
    "maudmiller4@gmail.com",
    "raffi127@gmail.com",
]


for _lst in RECIPIENTS.values():
    if ALWAYS.lower() not in {a.lower() for a in _lst}:
        _lst.append(ALWAYS)


def _to(key: str) -> str:
    """The To header for one captain — its RECIPIENTS list, comma-joined."""
    return ", ".join(RECIPIENTS[key])


# Per-captain brand colors (title-bar background). Email brand map
# confirmed by Eve 2026-07-17 (distinct from the Fiber Activations PNG
# colors). Rafael's Wireless block keeps the standard wireless blue
# (brand_title=False) so its orange title bar doesn't clash with the
# blue date band ("ok como está").
CAPTAINS: List[Captain] = [
    Captain("rafael", "Rafael", "rafael", title_bg="#E8612A", to=_to("rafael"), churn=[
        ChurnSource(_cap.open_ws_new_int,  _ni_render, "New Internet Churn",
                    fiber_tiers=True),
        ChurnSource(_cap.open_ws_wireless, _wl_render, "Wireless Churn",
                    brand_title=False,
                    wireless_tier_legend=True),
    ], boxes=_rafael_boxes()),
    # ----- Fiber (Aron retired → Chan; Tony + Sahil added 2026-07-17) -----
    # Wireless churn joined the fiber drafts 2026-07-29. It comes off the
    # per-captain Wireless tabs owners_metrics_churn fills from ONE org-wide
    # pull sliced by Captain's Bonus Teams — there are no per-captain wireless
    # views in Tableau. brand_title=False like Rafael's: wireless_churn.render
    # pins its own blue palette (title bar AND date band) and takes no title_bg
    # at all, so a brand color here is not just off-style, it raises TypeError.
    Captain("wayne", "Wayne", "fiber", title_bg="#E69138", to=_to("wayne"), churn=[
        ChurnSource(_own.open_ws_fiber_wayne, _ni_render, "New Internet Churn",
                    fiber_tiers=True),
        ChurnSource(_own.open_ws_wl_wayne, _wl_render, "Wireless Churn",
                    brand_title=False,
                    wireless_tier_legend=True),
    ], boxes=_fiber_boxes("wayne")),
    Captain("starr", "Starr", "fiber", title_bg="#9900FF", to=_to("starr"), churn=[
        ChurnSource(_own.open_ws_fiber_starr, _ni_render, "New Internet Churn",
                    fiber_tiers=True),
        ChurnSource(_own.open_ws_wl_starr, _wl_render, "Wireless Churn",
                    brand_title=False,
                    wireless_tier_legend=True),
    ], boxes=_fiber_boxes("starr")),
    Captain("chan", "Chan", "fiber", title_bg="#8A7465", to=_to("chan"), churn=[
        ChurnSource(_own.open_ws_fiber_chan, _ni_render, "New Internet Churn",
                    fiber_tiers=True),
        ChurnSource(_own.open_ws_wl_chan, _wl_render, "Wireless Churn",
                    brand_title=False,
                    wireless_tier_legend=True),
    ], boxes=_fiber_boxes("chan")),
    Captain("tony", "Tony", "fiber", title_bg="#001F5B", to=_to("tony"), churn=[
        ChurnSource(_own.open_ws_fiber_tony, _ni_render, "New Internet Churn",
                    fiber_tiers=True),
        ChurnSource(_own.open_ws_wl_tony, _wl_render, "Wireless Churn",
                    brand_title=False,
                    wireless_tier_legend=True),
    ], boxes=_fiber_boxes("tony")),
    Captain("sahil", "Sahil", "fiber", title_bg="#800020", to=_to("sahil"), churn=[
        ChurnSource(_own.open_ws_fiber_sahil, _ni_render, "New Internet Churn",
                    fiber_tiers=True),
        ChurnSource(_own.open_ws_wl_sahil, _wl_render, "Wireless Churn",
                    brand_title=False,
                    wireless_tier_legend=True),
    ], boxes=_fiber_boxes("sahil")),
    # Pat y Jess, 2026-09-03: las dos capitanias de fiber nuevas. Sus seis
    # cuadros salen igual que los de los otros cinco (mismos libros, cortados
    # por su slug), asi que `_fiber_boxes` alcanza.
    #
    # Llevan los DOS bloques de churn, como el resto de fiber: Eve guardo sus
    # vistas custom de New Internet en Tableau el 2026-09-03, que era lo unico
    # que faltaba.
    #
    # `to=""` a proposito: el destinatario real es el grupo de contactos
    # 'Captainship - <Nombre>', que todavia no existe para ellos, y un `to`
    # vacio hace que --send los SALTEE en vez de mandarle el reporte a quien no
    # corresponde. Los borradores igual se arman.
    Captain("pat", "Pat", "fiber", title_bg="#6F8691", to=_to("pat"), churn=[
        ChurnSource(_own.open_ws_fiber_pat, _ni_render, "New Internet Churn",
                    fiber_tiers=True),
        ChurnSource(_own.open_ws_wl_pat, _wl_render, "Wireless Churn",
                    brand_title=False,
                    wireless_tier_legend=True),
    ], boxes=_fiber_boxes("pat")),
    Captain("jess", "Jess", "fiber", title_bg="#C2379A", to=_to("jess"), churn=[
        ChurnSource(_own.open_ws_fiber_jess, _ni_render, "New Internet Churn",
                    fiber_tiers=True),
        ChurnSource(_own.open_ws_wl_jess, _wl_render, "Wireless Churn",
                    brand_title=False,
                    wireless_tier_legend=True),
    ], boxes=_fiber_boxes("jess")),
    # ----- B2B (5 buckets incl 120) -----
    # Carlos RETIRADO 2026-10-19: él mismo escribió (mail del 10/18 al reporte
    # del 10/17) "im no longer a captain on b2b so this can be stopped for me".
    # Tableau lo confirma: "Carlos's Team" ya no está en B2B Captain's Teams
    # (SFDC) desde el 10/14. Para volver a mandarlo, reponer esta entrada y
    # "carlos" en _GROUPS. Sigue en el To de los otros grupos (Luis/
    # Khalil/Luke) — eso no lo pidió frenar.
    Captain("eveliz", "Eveliz", "b2b", title_bg="#A64D79", to=_to("eveliz"), churn=[
        ChurnSource(_own.open_ws_b2b_eveliz, _ni_render, "Wireless Churn",
                    title_prefix="WIRELESS CHURN"),
    ]),
    # Luis RETIRADO 2026-11-03: "Luis's Team" ya no está en B2B Captain's Teams
    # (SFDC) y Luis Salazar figura en Blake's Team. Carlos a Maud y Eve: "if luis
    # is no longer showing people under his captainship then yes hes no longer a
    # captain and we can stop the report". Para volver a mandarlo, reponer esta
    # entrada y "luis" en _GROUPS.
    # Atef RETIRADO de B2B 2026-10-19 (Eve): "Atef's Team" ya no está en B2B
    # Captain's Teams (SFDC) desde el 10/14. Volvió el mismo día como flavor
    # "nds" — ver su entrada en el bloque NDS de abajo.
    # Luke Baldwin, 2026-10-01: mismo correo que Carlos (3 secciones). Su churn
    # sale de la vista all-teams cortada por su caja del board
    # (owners_metrics_churn.pull.make_b2b_board_roster_parser); su §2 dice
    # "Not available yet" hasta que SmartCircle cree "Luke's Team" en Tableau.
    # title_bg = la banda de su caja en el Org Sales Board (#A64B2A).
    Captain("luke", "Luke", "b2b", title_bg="#A64B2A", to=_to("luke"), churn=[
        ChurnSource(_own.open_ws_b2b_luke, _ni_render, "Wireless Churn",
                    title_prefix="WIRELESS CHURN"),
    ]),
    # Blake Welle, 2026-11-03 (Rafael; Eve: roll out). title_bg = the band of his
    # box on the Org Sales Board. Knocks stay behind PREVIEW_KINDS like every
    # other B2B captain.
    Captain("blake", "Blake", "b2b", title_bg="#B4B3F8", to=_to("blake"), churn=[
        ChurnSource(_own.open_ws_b2b_blake, _ni_render, "Wireless Churn",
                    title_prefix="WIRELESS CHURN"),
    ]),
    # ----- NDS -----
    Captain("khalil", "Khalil", "nds", boxes=_nds_boxes("Khalil"), title_bg="#EA4335", to=_to("khalil"), churn=[
        ChurnSource(_own.open_ws_nds_khalil, _ni_render, "Churn",
                    title_prefix="CHURN"),
    ]),
    Captain("colten", "Colten", "nds", boxes=_nds_boxes("Colten"), title_bg="#46BDC6", to=_to("colten"), churn=[
        ChurnSource(_own.open_ws_nds_colten, _ni_render, "Churn",
                    title_prefix="CHURN"),
    ]),
    Captain("jairo", "Jairo", "nds", boxes=_nds_boxes("Jairo"), title_bg="#FBBC04", to=_to("jairo"), churn=[
        ChurnSource(_own.open_ws_nds_jairo, _ni_render, "Churn",
                    title_prefix="CHURN"),
    ]),
    # Atef RETIRADO 2026-10-27: Carlos respondió al mail del 10/26 "Atef is
    # no longer a captain we can end this report". (Había vuelto como NDS el
    # 10/19, sin knocks.) Para volver a mandarlo, reponer su Captain("atef",
    # "Atef", "nds", ... churn open_ws_nds_atef, skip_kinds knocks) y "atef"
    # en la fila NDS de _GROUPS.
    # Dana Iverson, NDS, 2026-12-08 (Rafael/Eve); live 2026-12-09 (Eve). Same sections as Khalil/
    # Colten/Jairo. title_bg = the band of her Org Sales Board box (#596315,
    # olive; Eve recolored it 2026-12-08) — every rendered section follows it.
    Captain("dana", "Dana", "nds", boxes=_nds_boxes("Dana"), title_bg="#596315",
            date_bg="#98A72F", avg_bg="#EDF7A9", to=_to("dana"), churn=[
        ChurnSource(_own.open_ws_nds_dana, _ni_render, "Churn",
                    title_prefix="CHURN"),
    ]),
]

# Built but NOT live: no scheduled build, no block, no review link, no auto-send.
# Only an explicit `--only <key>` reaches them, to mail a sample. Roll out = move
# the entry up into CAPTAINS and add the key to its line in _GROUPS.
PREVIEW_CAPTAINS: List[Captain] = [
    # Jamis Garay, B2B, 2026-12-14 (Eve). Same recipe as Blake/Luke. Colors =
    # his Org Sales Board box as Eve recolored it the same day: band + gold
    # letters, owner names, day cells. Live from 2026-12-15 (Eve's OK), see
    # _LIVE_FROM.
    Captain("jamis", "Jamis", "b2b", title_bg="#2E7D32", title_fg="#F1C232",
            date_bg="#8BC34A", avg_bg="#BADABC", to=_to("jamis"),
            # Knocks on for him only (Eve 2026-12-14). Darius has granted
            # Office Access; Jamis and Ben have not, so they stay out as access
            # gaps and come in by themselves the day they do.
            live_kinds=frozenset({"daily_knocks", "knock_dispo"}), churn=[
        ChurnSource(_own.open_ws_b2b_jamis, _ni_render, "Wireless Churn",
                    title_prefix="WIRELESS CHURN"),
    ]),
]

# A preview captain goes live BY ITSELF on this Texas date. Why a date and not
# just moving the entry up: pushed in the afternoon, the 15-min checker on
# Lucy 3 (until 8pm) finds a captain with no report today, builds one and mails
# the whole list that same evening (Blake, 2026-11-03). Once the date is past,
# the entry can move up into CAPTAINS and its line here can go.
_LIVE_FROM: Dict[str, dt.date] = {"jamis": dt.date(2026, 12, 15)}


def _started(key: str) -> bool:
    from zoneinfo import ZoneInfo
    start = _LIVE_FROM.get(key)
    return start is not None and (
        dt.datetime.now(ZoneInfo("America/Chicago")).date() >= start)


CAPTAINS += [c for c in PREVIEW_CAPTAINS if _started(c.key)]
PREVIEW_CAPTAINS = [c for c in PREVIEW_CAPTAINS if not _started(c.key)]

BY_KEY = {c.key: c for c in CAPTAINS + PREVIEW_CAPTAINS}
_LIVE_KEYS = {c.key for c in CAPTAINS}


# ---------------------------------------------------------------------------
# BLOCKS — the unit of review (Eve, 2026-08-26)
# ---------------------------------------------------------------------------
# The 12 drafts used to be ONE artefact: one PDF, one link, one checkmark, and
# nothing could be approved until the last of the twelve had finished building
# and printing. Eve's ask: split the build into blocks so a block finishes,
# posts its own link inside the same 'Captainship Reports' thread, and can be
# approved and sent while the rest are still being assembled.
#
# ORDER IS THE SCHEDULE. This list is the order the drafts are built in AND the
# order their links go into the thread: Fiber first (Rafael, then Wayne+Starr,
# then Tony+Chan+Sahil), then B2B, then NDS. Reordering this list reorders both
# — there is no second place that says what comes first.
#
# Rafael sits under Fiber even though his FLAVOR is "rafael": the flavor is
# about which sections his email renders (his own Sheet, 9 sections), the block
# is about who gets reviewed together. Eve grouped him with Fiber.
@dataclass(frozen=True)
class Block:
    key: str                   # slug for --block, filenames and Slack markers
    label: str                 # what the Slack post calls it, e.g. "Fiber 1"
    captains: Tuple[str, ...]  # captain keys, in send order

    @property
    def members(self) -> List[Captain]:
        return [BY_KEY[k] for k in self.captains if k in BY_KEY]

    @property
    def who(self) -> str:
        """"Wayne, Starr" — the names for the Slack post and the log line."""
        return ", ".join(c.display_name for c in self.members)

    @property
    def heading(self) -> str:
        """How the Slack thread names this block: "Fiber 2 — Wayne" for a
        one-captain block, "Label (names)" for anything bigger, e.g. the
        catch-all "Unassigned" block."""
        if len(self.captains) == 1:
            return self.label
        return f"{self.label} ({self.who})"


# ONE CAPTAINSHIP PER BLOCK (Eve, 2026-09-23). The blocks used to group two to
# four captains behind one link, and one checkmark mailed all of them. More than
# once two of three drafts in a link were fine and the third was wrong, and the
# two good ones had to wait: approving meant sending the bad one too. Now every
# captainship is its own block — its own draft PDF, its own link, its own
# checkmark — so a wrong one is held alone. Chosen over "one emoji per captain
# on a shared link" because one link = one ✅ keeps the single rule nobody has
# to memorise (which colour is Chan?) and reuses every per-block lock as is.
#
# The block key IS the captain key ("tony"), so `--block tony` rebuilds or
# re-posts just him. _GROUPS (the old waves) only sets the ORDER and the
# "Fiber 2 — Wayne" name in the post; it is no longer a unit of anything.
_GROUPS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("Fiber 1", ("rafael",)),
    ("Fiber 2", ("wayne", "starr")),
    ("Fiber 3", ("tony", "chan", "sahil")),
    ("Fiber 4", ("pat", "jess")),
    ("B2B", ("eveliz", "luke", "blake", "jamis")),
    ("NDS", ("khalil", "colten", "jairo", "dana")),
)
_PER_CAPTAIN = [
    Block(k, f"{wave} — {BY_KEY[k].display_name}", (k,))
    for wave, keys in _GROUPS for k in keys if k in _LIVE_KEYS
]
# The old wave blocks, ONLY so the day the change was pushed (2026-09-23) keeps
# reading its own thread: its links carry the wave keys ("fiber-3"), and a
# checker that no longer knew them would call all six "not posted" and post
# fifteen new links on top. From 2026-09-24 (Texas date) on, per captain.
# Safe to delete this and the switch below any day after that.
_WAVES = [
    Block(f"fiber-{i}" if wave.startswith("Fiber") else wave.lower(),
          wave, keys)
    for i, (wave, keys) in enumerate(_GROUPS, start=1)
]
from zoneinfo import ZoneInfo as _ZoneInfo  # noqa: E402 — local to the switch
_BLOCKS: List[Block] = (
    _PER_CAPTAIN
    if dt.datetime.now(_ZoneInfo("America/Chicago")).date() >= dt.date(2026, 9, 24)
    else _WAVES)

# A captain added to CAPTAINS and forgotten here must NOT silently stop being
# built, reviewed and mailed — that is a report that quietly disappears, which
# is the one failure nobody notices. Anyone unclaimed lands in a trailing block
# of their own so they still get a link and a checkmark; the label says loudly
# that they need a home in _BLOCKS above.
_UNBLOCKED = tuple(c.key for c in CAPTAINS
                   if not any(c.key in b.captains for b in _BLOCKS))

# Owners que NO llevan seccion de knocks, aunque SI podamos entrar a su oficina.
# Observado y anotado, nunca inferido — igual criterio que CAMPAIGN_OVERRIDES en
# knocks_pull: una entrada de mas silencia una oficina entera sin que se note.
#
# francisco castillo, 2026-09-03. Su pagina de Disposition by Rep en ownerville
# no arma la grilla NUNCA: impersonacion OK ("22532 - Imperium Consultants"),
# pagina que carga, y cero filas de encabezado. Tres sondas lo fijan — el dia
# que fallo con el pin por defecto, el MISMO dia sin pin de campania, y otro dia
# distinto (2026-08-28): las tres devolvieron "0 headers". No es la campania, no
# es el dia y no es acceso; del lado de ownerville esa oficina no tiene grilla.
# Su pedido /knocks del 2026-08-31 ya habia muerto igual.
#
# Sin esta lista el correo de Pat NO SALE: su pull tira KnocksPullFailed, que es
# nota amarilla, y el guard de envio se niega a mandar un reporte con un hueco
# amarillo. La corrida programada no pasa --drop-owner, asi que el flag manual
# arreglaba las corridas a mano y dejaba rota la de las 06:15.
#
# SE SACA DE ACA en cuanto ownerville muestre su grilla — es lo unico que hay
# que chequear para revertirlo.
#
# 2026-09-14: SACADO. probe_knocks "Francisco Castillo" 2026-09-12 en Lucy 3
# devolvio la grilla con reps (Katie Dominguez 98 / 25, Mathew Contreras,
# Monserrat Villa Orozco...). Eve: "tenemos acceso a la oficina de francisco
# castillo pero no se esta generando su knocks report".
# Eve 2026-11-13, "hasta que yo te avise": ownerville sends both offices to
# Maxamad Aden's 23066 (even by office number, 21757 / 23425), so their boards
# come back yellow and hold Colten's / Jairo's mail every morning. Out until
# Eve says they are fixed.
DROP_KNOCK_OWNERS: tuple = ("Karrington Moody", "Justin Fermin")

# Owners que SI llevan board de knocks en una capitania aunque NO esten en su
# bloque del Org Sales Board (el roster normal). Se suman al final de
# owner_names(), asi entran igual al draft de la manana, al mail nocturno y al
# knocks_access_watch. Sin Office Access todavia, el pull cae como access gap
# y el owner queda afuera solo (regla de Eve 2026-09-03) — el dia que lo
# otorgan aparece sin tocar nada.
#
# nuri burgos -> rafael, 2026-09-14 (Eve: "agregues los knocks reports de Nuri
# burgos en la capitania de rafael aunque estrictamente no sea parte de ella").
# Oficina ownerville 20593 (22 Select Inc), acceso pedido ese dia.
# OUT 2026-10-05 (Eve): Nuri se paso a la capitania de CHAN y tiene filas en su
# bloque del Org Sales Board, asi que sus knocks entran por el roster normal de
# Chan — ya no hace falta esta entrada (y dejarla la mandaria tambien con Raf).
#
# shealey miller -> rafael + chan, 2026-09-24 (Rafael, mail "daily knocks":
# "attach her knocks data to Chan and I's each captainship email"; Eve: "solo
# para los knocks reports, sus numeros de ventas y metricas no"). Maneja la
# oficina 23858 (Azul Connections Inc 2nd) de Angel Padilla — Angel tiene DOS
# oficinas, asi que el nombre esta clavado al numero en
# shared/ownerville_office_pins.py. Sale una sola vez por noche en el mail de
# las 9 PM aunque este en dos capitanias (state.office_sent).
EXTRA_KNOCK_OWNERS: Dict[str, Tuple[str, ...]] = {
    "rafael": ("Shealey Miller",),
    # jaden prevost -> chan, 2026-12-01 (Chan Park: "added to this for the
    # knocks and daily knocks history", ownerville 24313). Solo knocks, igual
    # que Shealey; oficina clavada en shared/ownerville_office_pins.py.
    "chan": ("Shealey Miller", "Jaden Prevost"),
}

# Knock boards for ANOTHER campaign than the owner's normal pin, captain ->
# ((owner, campaign id, board tag), ...). Rafael 2026-10-20 (mail "ANOTHER
# FAVOR:)" de Chan): "We can attach the knocking report to Chan's captainship
# email, he's helping both these guys out" — sus knocks de QUANTUM FIBER
# (campaña 7, RES-ATT-Quantum Fiber) en el mail de Chan. Los tres venden AT&T
# tambien, asi que su pin global (knocks_pull.CAMPAIGN_OVERRIDES) queda en 3:
# esto es una tabla APARTE, etiquetada "<owner> (Quantum Fiber)", sin columna
# de apps (las apps de la PSS son de AT&T) y fuera del resumen de Chan (no se
# suman knocks de dos campañas). No va en EXTRA_KNOCK_OWNERS a proposito: esa
# lista tambien arma el mail de las 9 PM y el knocks_access_watch.
EXTRA_CAMPAIGN_KNOCK_OWNERS: Dict[str, Tuple[Tuple[str, str, str], ...]] = {
    # 2026-10-21: solo David (oficina 23565) tiene Office Access; probe_knocks
    # campaign=7 del 10/20 trajo sus reps. Myles Neal y Angel Padilla vuelven
    # cuando den acceso (Angel: 2 oficinas, 22400 Azul / 23858 — chequear).
    "chan": (("David Pancoast", "7", "Quantum Fiber"),),
}

BLOCKS: List[Block] = _BLOCKS + (
    [Block("unassigned", "Unassigned (add them to config.BLOCKS)", _UNBLOCKED)]
    if _UNBLOCKED else [])

BLOCK_BY_KEY = {b.key: b for b in BLOCKS}


def block_of(captain_key: str) -> Block:
    """The block a captain belongs to. KeyError if the key isn't a captain."""
    for b in BLOCKS:
        if captain_key in b.captains:
            return b
    raise KeyError(f"{captain_key!r} is not in any block (and not a captain?)")


def captains_in_order() -> List[Captain]:
    """All 12 captains in BLOCK order — the order they build and mail in.

    Use this instead of CAPTAINS anywhere order is visible (the build loop, the
    review PDF, the send list). CAPTAINS keeps its own roster order because
    that is how the recipient lists read in a diff."""
    return [c for b in BLOCKS for c in b.members]
