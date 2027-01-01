"""Captainship Reports se mandan SOLOS — después de revisarlos como los revisa Eve.

Eve 2026-10-05: "a partir de mañana quiero que los captainship reports se envíen
solos sin gate", con tres condiciones:

  1. que no salga un reporte con una sección faltante (ese día a Tony no le
     salía el screenshot de Fiber Activations);
  2. que no salga si los trackers de Tableau están sin actualizar (la alerta de
     Megan "Country Trackers — board(s) held for stale"): si los trackers están
     viejos, los reportes de capitanes probablemente también;
  3. que lo que "carga bien" se mire de verdad, como ella lo mira con el gate:
     la columna del día más reciente, el formato de los números, la fuente, el
     estilo (ese mismo día la caja de Luke venía mal).

Y la regla de qué hacer con cada cosa: lo que se arregla re-corriendo, se
re-corre (y el link de revisión queda igual, ya re-sellado); lo que no depende
de nosotros (Tableau atrasado, una falla que sigue después de re-armar) frena a
ESE capitán y avisa — en el hilo de #revision-emails y en UN hilo diario de
#claudecorrections-and-requests, aunque fallen varios.

QUÉ NO CAMBIA. El link de revisión se sigue posteando a las 07:15 igual que
siempre (Eve: "igualmente mandame link de revisión para estar seguros"). Un ✅
humano sigue mandando, aunque el chequeo haya frenado al capitán. El guardián de
run.py --send-reviewed (nunca mandar una sección amarilla, nunca mandar un .eml
distinto del PDF sellado) sigue ahí abajo de todo esto.

FALLA CERRADO. Si la revisión visual no puede correr (sin llave de la API, sin
saldo, un error), el capitán NO sale solo: queda esperando el ✅ y se avisa que no
se pudo revisar. Un chequeo que no corrió no es un chequeo que pasó.

UN CAPITÁN NO FRENA A LOS OTROS. Cada capitán es su propio bloque desde 9/23;
se juzga y se manda por separado.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from automations.captainship_drafts import config
from automations.captainship_drafts import email_build

# Desde cuándo vale (Eve 2026-10-05: "a partir de mañana"). Antes de esta fecha el
# gate se comporta como siempre: ✅ de lunes a viernes, weekend_release sáb/dom.
ENABLED_FROM = dt.date(2026, 10, 6)
# Perilla de apagado: False = vuelve el gate manual (y weekend_release) sin tocar
# nada más. `review_gate --check --no-auto` hace lo mismo por una corrida.
ENABLED = True

# Cuántas veces por día se re-arma solo a un capitán por algo que "se arregla
# re-corriendo". Una: si después de re-armarlo sigue mal, no es pasajero y
# re-armarlo cada quince minutos sólo gasta Tableau y deja el hilo lleno.
MAX_REBUILDS = 1

# La revisión visual. Opus porque es la que tiene que ver lo que ve Eve: una caja
# con otra fuente, un 0.4285714 donde los demás dicen 43%.
MODEL = "claude-opus-5-5"

# Qué tracker de Tableau alimenta a cada tipo de capitanía. La caja de Rafael es
# fiber (ATT). Ver tableau_screenshots/freshness.EXTRACTS.
TRACKER_FOR_FLAVOR = {
    "rafael": "tableau:tracker_att",
    "fiber": "tableau:tracker_att",
    "b2b": "tableau:tracker_b2b",
    "nds": "tableau:tracker_nds",
}

AUTO_ID = "auto-check"
AUTO_WHO = "auto-check (no issues found)"

# Marcadores del hilo de #revision-emails. Llevan la clave del capitán (y la
# huella del motivo en el HELD) para decirse UNA vez: el chequeo corre cada 15'.
HELD_MARKER = "CAPTAINSHIP-AUTO-HELD"
REBUILT_MARKER = "CAPTAINSHIP-AUTO-REBUILT"

TABLEAU_CAUGHT_UP = ("Tableau updated after the draft was built — rebuilding it "
                     "with the new data")

# TABLEAU ATRASADO = ESPERAR, NO FRENAR (Eve 2026-10-21: "si los trackers fueron
# actualizados luego de completar las capitanias, siempre recorras de nuevo y me
# armes los emails con los ultimos numeros, pero no que me frenes todo y me hagas
# revisar manualmente"). En dos semanas el tracker atrasado freno 9 dias y casi
# siempre termino en un ✅ a mano a las 13:00-14:48 sobre el mismo draft viejo.
# Ahora: mientras Tableau esta atrasado el capitan ESPERA en silencio (sin link,
# sin @, sin corrections); si se pone al dia se re-arma y sale
# (TABLEAU_CAUGHT_UP); si a TABLEAU_DEADLINE sigue atrasado, se re-arma UNA vez
# con lo ultimo que haya y sale igual.
TABLEAU_DEADLINE = dt.time(12, 0)       # hora Central
TABLEAU_WAIT = "waiting for Tableau to update"
TABLEAU_DEADLINE_REBUILD = ("Tableau still behind at 12:00 — rebuilt with the "
                            "latest numbers it had")
# Los motivos que son "re-armar por Tableau": no gastan el re-armado del dia.
# NÚMEROS A MEDIAS = NO SALE (Eve 2026-12-08: "si tableau sigue mal y los
# numeros siguen incompletos, no lo mandes"). El 12/8 el lunes llegó a medias y
# el control de arriba no lo vio (solo mira la FECHA del extract): Colten,
# Jairo, Khalil y Pat salieron con el lunes incompleto. Ahora se mira la sección
# del capitán en el ORG Sales Board: si ayer está por debajo de la mitad del
# mismo día de la semana pasada (board_emails.auto_send.short_sections), queda
# FRENADO y avisa EN EL MOMENTO (con @ y ✅); a las 12:00 CT, si sigue igual,
# avisa otra vez. Nunca sale solo. Cuando la sección se completa, se re-arma una vez y sigue normal.
FLAVOR_SECTION = {
    "rafael": "ATT Fiber Team",
    "fiber": "ATT Fiber Team",
    "nds": "ATT NDS Team",
    "b2b": "B2B",
}
BOARD_CAUGHT_UP = ("the board's numbers came in complete after the draft was "
                   "built — rebuilding it with them")
# FERIADOS: días de NÚMEROS en que casi no se vende y el tablero queda bajo la
# mitad sin que falte nada. 12/25/2026: Fiber 5, NDS 50, B2B 1; los dueños con
# lectura de SaraPlus coincidían exacto (Eve 2026-12-26). Se anota la fecha
# DESPUÉS de comprobarla, por eso son fechas sueltas y no una regla por año.
# Solo capitanías: el Org email usa short_sections sin esto.
HOLIDAYS = (dt.date(2026, 12, 25),)
HOLIDAY_REBUILD = ("low numbers confirmed as the holiday, not missing data — "
                   "rebuilt with the latest numbers")
TABLEAU_REBUILDS = (TABLEAU_CAUGHT_UP, TABLEAU_DEADLINE_REBUILD,
                    BOARD_CAUGHT_UP, HOLIDAY_REBUILD)


def is_holiday(today: dt.date) -> bool:
    """`today` = día del envío; los números son del día anterior."""
    return today - dt.timedelta(days=1) in HOLIDAYS


def board_shortfalls(today: dt.date) -> List[str]:
    """Secciones del ORG Sales Board cuyo AYER se ve a medias. Si no se puede
    leer el board, no dice nada (la revisión visual igual mira el draft)."""
    if is_holiday(today):
        return []
    try:
        from automations.board_emails import auto_send as BA
        return BA.short_sections(BA._org_grid(), today - dt.timedelta(days=1))
    except Exception as e:  # noqa: BLE001
        print(f"  (chequeo de números completos salteado: "
              f"{type(e).__name__}: {e})", flush=True)
        return []


def _short_for(flavor: str, shortfalls: Sequence[str]) -> List[str]:
    sec = FLAVOR_SECTION.get(flavor or "")
    if not sec:
        return []
    return [s for s in shortfalls
            if s.lower().startswith(sec.lower() + " looks half-loaded")]


def _board_repulling(state: dict) -> bool:
    from automations.captainship_drafts import board_repull
    return board_repull.running(state, _ct_now())


def _ct_now() -> dt.datetime:
    from automations.shared.weekend_release import CENTRAL
    return dt.datetime.now(CENTRAL).replace(tzinfo=None)


def past_tableau_deadline(today: dt.date) -> bool:
    """Un dia viejo (re-corrida) ya paso el corte; hoy, a las 12:00 CT."""
    now = _ct_now()
    return today < now.date() or (today == now.date()
                                  and now.time() >= TABLEAU_DEADLINE)

_OUTPUT_DIR = Path(__file__).resolve().parents[2] / "output"
STATE_DIR = _OUTPUT_DIR / "state" / "captainship_autosend"


def is_on(today: dt.date, *, enabled: bool = True) -> bool:
    return bool(enabled and ENABLED and today >= ENABLED_FROM)


def incident_key(today: dt.date) -> str:
    """UN hilo por día en #claudecorrections, fallen uno o seis (Eve: "si falla
    más de un reporte lo pongas todo dentro del mismo hilo diario")."""
    return f"captainship-autosend-{today.isoformat()}"


# --------------------------------------------------------------------------
# estado del día (local: todo el ciclo corre en Lucy 3)
# --------------------------------------------------------------------------
def _state_path(today: dt.date) -> Path:
    return STATE_DIR / f"{today.isoformat()}.json"


def load_state(today: dt.date) -> dict:
    try:
        return json.loads(_state_path(today).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — sin archivo = día nuevo
        return {}


def save_state(today: dt.date, state: dict) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        _state_path(today).write_text(json.dumps(state, indent=1),
                                      encoding="utf-8")
    except OSError:
        pass


def local_sent(today: dt.date) -> Set[str]:
    """Los capitanes que el envío automático YA mandó hoy. Es el candado de los
    que salieron sin link (y por lo tanto sin hilo donde anotarse)."""
    return set(load_state(today).get("sent") or [])


def mark_local_sent(today: dt.date, keys) -> None:
    if not keys:
        return
    state = load_state(today)
    state["sent"] = sorted(set(state.get("sent") or []) | set(keys))
    save_state(today, state)


def _eml(today: dt.date, key: str) -> Path:
    return _OUTPUT_DIR / f"captainship_draft_{key}_{today:%Y%m%d}.eml"


# --------------------------------------------------------------------------
# mientras se arma: salen los que ya terminaron (Eve 2026-10-06)
# --------------------------------------------------------------------------
# Un .eml recién escrito puede estar a medio escribir (el .html va después).
SETTLE_SECONDS = 90


def _etime_seconds(etime: str) -> Optional[int]:
    """`ps -o etime` → segundos: [[dd-]hh:]mm:ss."""
    try:
        days, _, rest = etime.strip().rpartition("-")
        parts = [int(x) for x in rest.split(":")]
        while len(parts) < 3:
            parts.insert(0, 0)
        h, m, s = parts
        return (int(days) if days else 0) * 86400 + h * 3600 + m * 60 + s
    except ValueError:
        return None


def build_started(ps_output: Optional[str] = None) -> Optional[float]:
    """Cuándo arrancó el armado de capitanías que está corriendo (epoch), o None
    si no hay ninguno / no se pudo leer. El más viejo manda: el agente de las
    07:15 (`review_gate --ensure-posted`) es el padre de cada `run.py` que lanza,
    y un .eml escrito antes de que él arrancara puede ser de un intento que
    estaba mal (Eve 2026-10-06: ese día la cadena de las 4 AM no los dejó)."""
    if ps_output is None:
        try:
            ps_output = subprocess.run(
                ["ps", "-axo", "pid=,etime=,command="], capture_output=True,
                text=True, timeout=20).stdout
        except Exception:  # noqa: BLE001 — sin ps = no se sabe = esperar
            return None
    oldest = None
    for line in ps_output.splitlines():
        bits = line.split(None, 2)
        if len(bits) < 3 or "automations.captainship_drafts" not in bits[2]:
            continue
        # El chequeo mismo (y lo que lanza para mandar) no es un armado.
        if bits[0] == str(os.getpid()) or "--check" in bits[2] \
                or "--send-reviewed" in bits[2]:
            continue
        secs = _etime_seconds(bits[1])
        if secs is not None and (oldest is None or secs > oldest):
            oldest = secs
    return None if oldest is None else time.time() - oldest


def fresh_from_build(today: dt.date, key: str, since: float,
                     now: Optional[float] = None) -> bool:
    """¿El .eml de este capitán lo escribió el armado en curso y ya se asentó?"""
    p = _eml(today, key)
    if not p.exists():
        return False
    mtime = p.stat().st_mtime
    now = time.time() if now is None else now
    return mtime >= since and now - mtime >= SETTLE_SECONDS


def eml_sha(today: dt.date, key: str) -> Optional[str]:
    p = _eml(today, key)
    if not p.exists():
        return None
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


# --------------------------------------------------------------------------
# 1. el .eml: ¿está entero?
# --------------------------------------------------------------------------
def _parse(today: dt.date, key: str):
    from email import policy
    from email.parser import BytesParser
    p = _eml(today, key)
    return BytesParser(policy=policy.default).parsebytes(p.read_bytes())


def _html_and_images(msg) -> Tuple[str, Dict[str, Tuple[str, bytes]]]:
    html, imgs = "", {}
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype == "text/html" and not html:
            html = part.get_content()
        elif ctype.startswith("image/"):
            cid = (part.get("Content-ID") or "").strip()[1:-1]
            imgs[cid] = (ctype, part.get_payload(decode=True) or b"")
    return html, imgs


def pending_sections(html: str) -> List[str]:
    """Las secciones que el draft dice que no pudo capturar (la nota amarilla).
    Mismo regex que el guardián de run.py --send-reviewed."""
    mark = email_build.PENDING_MARK
    if mark not in html:
        return []
    found = re.findall(r"—\s*([^<>—]{1,80}?)\s*" + re.escape(mark), html)
    return list(dict.fromkeys(f.strip() for f in found)) or ["(sin nombre)"]


def structural_issues(today: dt.date, key: str) -> List[str]:
    """Lo que se ve sin mirar las imágenes: falta el draft, no tiene cuerpo, una
    imagen rota, una sección que dice "could not be captured". Todo esto se
    arregla re-armando (o no, y entonces frena)."""
    p = _eml(today, key)
    if not p.exists() or p.stat().st_size == 0:
        return ["the draft was never built"]
    try:
        html, imgs = _html_and_images(_parse(today, key))
    except Exception as e:  # noqa: BLE001 — un .eml ilegible ES el problema
        return [f"the draft cannot be read ({type(e).__name__})"]
    out = []
    if not html:
        return ["the draft has no body"]
    refs = re.findall(r'src="cid:([^"]+)"', html)
    if not imgs:
        out.append("the draft has no images")
    broken = [r for r in refs if r not in imgs]
    if broken:
        out.append(f"{len(broken)} broken image(s) in the email")
    empty = [c for c, (_t, b) in imgs.items() if len(b) < 200]
    if empty:
        out.append(f"{len(empty)} empty image(s)")
    for sec in pending_sections(html):
        out.append(f"missing section: {sec} (could not be captured)")
    return out


# --------------------------------------------------------------------------
# 2. Tableau: ¿los trackers están al día?
# --------------------------------------------------------------------------
def caught_up_after_build(today: dt.date, key: str) -> bool:
    """¿El tracker se puso al día DESPUÉS de armar este draft? (Eve 2026-12-01)

    Desde que el armado arranca 08:30, casi siempre se arma con Tableau ya al
    día: re-armarlo igual era el doble armado que demoraba los mails. Se mira la
    hora de los archivos de frescura contra la del .eml. Sin .eml o sin esos
    archivos no hay cómo saberlo: True, como antes (re-armar de más es lento,
    mandar datos viejos es peor)."""
    try:
        from automations.tableau_screenshots import freshness as fr
        eml = _eml(today, key)
        if not eml.exists():
            return True
        marks = [p.stat().st_mtime
                 for p in (getattr(fr, "CAUGHT_UP_FILE", None),
                           getattr(fr, "VERDICT_FILE", None))
                 if p is not None and Path(p).exists()]
        if not marks:
            return True
        return max(marks) > eml.stat().st_mtime
    except Exception:  # noqa: BLE001
        return True


def tableau_status(today: dt.date) -> Tuple[Dict[str, str], Dict[str, str],
                                            List[str]]:
    """({extract: por qué sigue atrasado}, {extract: se puso al día},
    [fuentes congeladas que pegó un pull de captainship hoy]).

    Los trackers: `_held_today.json` dice qué boards se retuvieron esta mañana
    por extract viejo (la alerta de Megan). Si después el catch-up los volvió a
    medir y dieron frescos, el extract figura READY en `_freshness.json` — eso es
    "se puso al día" y los drafts que se armaron antes hay que re-armarlos.

    Las fuentes: `shared/tableau_freshness` deja un archivo por fuente atrasada
    con los reportes que la usaron. Si uno es de captainship, el draft se armó
    con datos viejos y no hay re-corrida que lo arregle hasta que Tableau cargue.
    """
    stale: Dict[str, str] = {}
    recovered: Dict[str, str] = {}
    try:
        from automations.tableau_screenshots import freshness as fr
        held = fr.read_held(today)
        ready = fr._read_verdicts(today)
        # att / nds / b2b never write READY (stability gate); the catch-up
        # records them here instead once it re-measures them settled.
        ready.update(getattr(fr, "read_caught_up", lambda _d: {})(today))
        for bid, why in held.items():
            eid = fr.extract_for_board(bid)
            if not eid:
                continue
            if eid in ready:
                recovered[eid] = ready[eid]
            else:
                stale.setdefault(eid, why)
    except Exception as e:  # noqa: BLE001
        print(f"  (trackers: no pude leer el estado — {type(e).__name__}: {e})",
              flush=True)
    sources: List[str] = []
    try:
        from automations.shared import tableau_freshness as tf
        for p in sorted(tf.STATE_DIR.glob(f"*-{today.isoformat()}.json")):
            try:
                st = json.loads(p.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            if not st.get("alerted"):
                continue
            if any("captainship" in str(r) for r in st.get("reports") or []):
                sources.append(f"{st.get('view') or p.stem} (data only "
                               f"through {st.get('newest') or '?'})")
    except Exception as e:  # noqa: BLE001
        print(f"  (fuentes Tableau: no pude leer el estado — "
              f"{type(e).__name__}: {e})", flush=True)
    return stale, recovered, sources


# --------------------------------------------------------------------------
# 3. la revisión visual — lo que hace Eve con el PDF
# --------------------------------------------------------------------------
_SCHEMA = {
    "type": "object",
    "properties": {
        "ok": {"type": "boolean"},
        "issues": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "image": {"type": "integer"},
                "section": {"type": "string"},
                "problem": {"type": "string"},
                "severity": {"type": "string", "enum": ["blocker", "minor"]},
            },
            "required": ["image", "section", "problem", "severity"],
            "additionalProperties": False}},
    },
    "required": ["ok", "issues"],
    "additionalProperties": False,
}

_SYSTEM = """You are the last check before a daily "Captainship Report" email \
goes out to a sales captain and their team. A person used to open every one of \
these and approve it by hand; you now do that review. Look at every image the \
way that careful reviewer would and decide if the email is fit to send.

The report covers REPORT_DAY (given below). Check:

1. MISSING DATA (blocker): a section that says it "could not be captured", a \
blank or nearly blank image, an image showing a login page / error / loading \
spinner / browser chrome, a table cut off mid-row or mid-column, a box with its \
header but no rows.

2. LATEST DAY (blocker): any table or chart laid out one column (or bar/point) \
per DAY must include REPORT_DAY as its newest day. Ending on an earlier day is a \
blocker. A REPORT_DAY column whose cells are ALL blank while the earlier days \
have numbers is a blocker. Weekly, week-to-date, monthly or cumulative tables do \
not need a day column; do not flag them for it. Dates may be written 10/4, \
10/4/26, Sun 10/4, Oct 4, etc.
SUNDAY EXCEPTION: when REPORT_DAY is a Sunday, a quiet day is normal — a blank \
or zero REPORT_DAY column is fine, and so is a Tableau table (the screenshots \
with dropdown filters on top) that simply has NO REPORT_DAY column: Tableau \
drops a day column when nobody has a row that day. Never treat that as a blocker \
on a Sunday; at most mention it as minor. Christmas Day (12/25) gets this same \
exception, on any weekday.
Do not compare SALES with ACTIVATIONS: sales tables (Product Summary, Captain \
Team units) and activation tables (Tableau "Captain Team Stats", activation \
weeks) count different things on different days; a sales number on REPORT_DAY \
says nothing about whether activations exist that day.

3. NUMBER FORMAT (blocker): inside one table, a column's numbers must share one \
format. Flag raw long decimals (0.4285714) where the rest show %, date serials \
(45934), "#REF!", "#N/A", "#DIV/0!", "#VALUE!", "#ERROR!", "Loading...", \
negative signs or currency where the rest have none, wildly different decimals.

4. STYLE (blocker): a table or box whose font, font size, colours, borders or \
alignment clearly differ from the other boxes of the same kind in this email \
(looks pasted in from somewhere else), overlapping or clipped text, unreadably \
small text, a header row that lost its colour band.

5. COPIED NUMBERS (blocker): two sections that measure different things must \
not show the same figures. Always compare New Internet churn with Wireless \
churn for the same bucket (0-30, 30, 60, 90): if the REPORT_DAY column of one \
repeats the other cell for cell (same %, same counts, same reps), that is a \
blocker — the data source served the wrong view.

CHURN TABLES (New Internet / Wireless 0-30, 30, 60, 90 days, one column per \
day) are dated by the MORNING they were pulled, so their newest column is \
normally the day AFTER REPORT_DAY. That column is not a "future" day and is \
never an issue; the REPORT_DAY rule above is met by it. Its figures repeating \
the column before it cell for cell is also normal — the 30/60/90 buckets often \
do not move overnight. Only if EVERY bucket of that section, 0-30 included, \
repeats the column before it may you mention it, and only as minor.

ACCEPTED, never an issue: grey notes saying "no data available" or "not \
available yet"; a Captain Team Stats board under a grey note saying it shows \
an earlier week because there are no activations yet this week (its tables \
end on that week, not on REPORT_DAY, and that is correct); a Captain Team \
Stats board under a grey note saying Tableau loads activations a day late, \
whose REPORT_DAY column is missing or blank (the day before REPORT_DAY must \
still be there — ending earlier than that is still a blocker); a churn table \
(New Internet / Wireless, any bucket) with fewer reps than its sibling buckets \
— even one to three rows — because churn images list ONLY reps whose newest \
column is above 0.00%; reps at 0% are left out on purpose, so a short churn \
table that ends cleanly under its last row is complete, not cut off; \
the "2nd Rounds Done By The Owner" table (navy header, gold date bar, one row per \
owner, week to date): its own look, its dashes, its * marks and its zeros are all \
correct; \
zero values that are formatted like their neighbours; a \
consistent house style you merely would have designed differently; slight softness in a small table, which is enlarged for this review only.

Report blockers (would refuse to send) and minors (would mention but still \
send). ok = true when there are no blockers. Refer to images by their number \
and name the section they sit under. Be concrete: "Cancel Rate box ends on \
10/3, no 10/4 column", not "dates look off". Write every section name and \
problem in English, and keep each problem to ~12 words: say WHAT is wrong, \
not the proof (no averages, unit counts, per-rep numbers) — they are posted to \
Slack as is. When several columns or boxes of one section share the same fault, \
report it ONCE ("NI 0-30/30/60/90 columns for 10/6 copy the Wireless ones"), \
not once per column."""


# The cache of a visual review is keyed by the draft AND the rules it was judged
# by: changing _SYSTEM must re-review today's drafts, not reuse the old verdict.
PROMPT_ID = hashlib.sha256(_SYSTEM.encode("utf-8")).hexdigest()[:8]


def _api_client():
    from automations.shared.pkg import ensure
    anthropic = ensure("anthropic")
    from automations.brand_audit import credentials
    return anthropic, credentials.anthropic_client()


# Con mas de 20 imagenes en un pedido la API rechaza las de mas de 3000 px de
# lado (con menos, las de 8000), y achica sola todo lo que pasa de 2576.
MAX_SIDE_PX = 2560


def _shrink(ctype: str, data: bytes) -> Tuple[str, bytes]:
    """Achica lo que la API rechazaria por peso O por lado; el mail no cambia.

    Se miraba solo el peso: una captura larga y liviana iba entera, y un
    rechazo deja sin revisar a todo el capitan."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        if len(data) <= 3_500_000:
            if max(im.size) <= MAX_SIDE_PX:
                return ctype, data
            im = im.convert("RGB")
            im.thumbnail((MAX_SIDE_PX, MAX_SIDE_PX))
            buf = io.BytesIO()
            im.save(buf, "PNG")
            if buf.tell() <= 3_500_000:
                return "image/png", buf.getvalue()
        im.thumbnail((2400, 2400))
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=88)
        return "image/jpeg", buf.getvalue()
    except Exception:  # noqa: BLE001 — sin PIL, va como está y que la API decida
        return ctype, data


def _enlarge_small(ctype: str, data: bytes) -> Tuple[str, bytes]:
    """Agranda las tablas chicas SOLO para la revision; el mail no cambia.

    Eve 2026-11-04: las cajas de churn de Blake (444 px de ancho) frenaron por
    "blurry, tiny font" y celdas vacias, y ninguna de las dos cosas estaba: el
    PDF tenia la misma letra en las 5 cajas y todos los valores de la hoja.
    Salta logos (lado menor < 300) y lo que ya es ancho."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        w, h = im.size
        factor = min(3, 2400 // max(w, h))
        if w >= 900 or min(w, h) < 300 or factor < 2:
            return ctype, data
        buf = io.BytesIO()
        im.convert("RGB").resize((w * factor, h * factor),
                                 Image.LANCZOS).save(buf, "PNG")
        return "image/png", buf.getvalue()
    except Exception:  # noqa: BLE001 — sin PIL o imagen rara, va como esta
        return ctype, data


def _visual_content(today: dt.date, key: str) -> list:
    msg = _parse(today, key)
    html, imgs = _html_and_images(msg)
    order: List[str] = []

    def _slot(m):
        cid = m.group(1)
        if cid not in order:
            order.append(cid)
        return f" [IMAGE {order.index(cid) + 1}] "

    text = re.sub(r'<img[^>]*src="cid:([^"]+)"[^>]*>', _slot, html)
    text = re.sub(r"<(br|/p|/div|/li|/h\d|/tr)[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    import html as _h
    text = _h.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()[:8000]

    rd = email_build.reported_date(today)
    cap = config.BY_KEY.get(key)
    content: list = [{"type": "text", "text": (
        f"REPORT_DAY: {rd:%A} {rd.month}/{rd.day}/{rd:%Y}\n"
        f"Captain: {cap.display_name if cap else key} "
        f"({cap.flavor if cap else '?'})\n\n"
        f"EMAIL TEXT (images shown as [IMAGE n]):\n{text}")}]
    for i, cid in enumerate(order, 1):
        ctype, data = imgs.get(cid, ("", b""))
        if not data:
            continue
        ctype, data = _enlarge_small(*_shrink(ctype, data))
        content.append({"type": "text", "text": f"IMAGE {i}:"})
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": ctype,
            "data": base64.b64encode(data).decode("ascii")}})
    return content


def visual_review(today: dt.date, key: str, *, client=None,
                  prior: Sequence[str] = ()) -> dict:
    """{'ok': bool, 'issues': [...]} — o una excepción si no se pudo revisar.

    `prior` = los bloqueos que una revisión anterior de HOY le encontró a este
    capitán. Se le piden de vuelta uno por uno: el 10/6 Wayne, Chan y Sahil
    tenían el churn NI copiado de Wireless, se re-armaron con la misma fuente
    mala, y la segunda mirada (sin saber qué buscar) los dejó salir."""
    if client is None:
        anthropic, client = _api_client()
    else:
        anthropic = None
    body = {"output_config": {"effort": "high", "format": {
        "type": "json_schema", "schema": _SCHEMA}}}
    content = _visual_content(today, key)
    if prior:
        content.insert(1, {"type": "text", "text": (
            "AN EARLIER REVIEW OF THIS REPORT TODAY FOUND THESE BLOCKERS. It was "
            "rebuilt since, but a rebuild re-reads the same sources and often "
            "fixes nothing. Check each one again specifically; if it is still "
            "there, report it again as a blocker:\n- "
            + "\n- ".join(prior))})
    messages = [{"role": "user", "content": content}]
    try:
        resp = client.messages.create(
            model=MODEL, max_tokens=8000, system=_SYSTEM, messages=messages,
            extra_headers={"anthropic-beta": "server-side-fallback-2026-07-01"},
            extra_body={**body, "fallbacks": "default"})
    except Exception as e:  # noqa: BLE001
        if anthropic is None or not isinstance(e, anthropic.BadRequestError):
            raise
        resp = client.messages.create(model=MODEL, max_tokens=8000,
                                      system=_SYSTEM, messages=messages,
                                      extra_body=body)
    if resp.stop_reason in ("refusal", "max_tokens"):
        raise RuntimeError(f"visual review did not finish ({resp.stop_reason})")
    text = "".join(b.text for b in resp.content
                   if getattr(b, "type", "") == "text")
    out = json.loads(text)
    out["ok"] = not [i for i in out.get("issues") or []
                     if i.get("severity") == "blocker"]
    return out


def _issue_line(i: dict) -> str:
    sec = (i.get("section") or "").strip()
    return f"{sec + ': ' if sec else ''}{(i.get('problem') or '').strip()}"


# --------------------------------------------------------------------------
# la decisión, por capitán
# --------------------------------------------------------------------------
class Verdict:
    """Qué se hace hoy con un capitán.

    send     — sale solo.
    fixable  — algo que re-armar arregla (sección faltante, imagen rota, lo que
               vio la revisión visual, Tableau que se puso al día después).
    blocked  — algo que re-armar NO arregla ahora (no se pudo revisar, sigue
               mal después de re-armar). Espera ✅ o el arreglo.
    waiting  — Tableau atrasado antes de las 12:00 CT: espera callado, sin ✅.
    """

    def __init__(self, key: str):
        self.key = key
        self.fixable: List[str] = []
        self.blocked: List[str] = []
        self.waiting: List[str] = []
        self.minor: List[str] = []

    @property
    def send(self) -> bool:
        return not self.fixable and not self.blocked and not self.waiting

    def held_reasons(self) -> List[str]:
        """Lo que va al gate: los motivos, o solo la espera de Tableau."""
        return self.reasons() or ([TABLEAU_WAIT] if self.waiting else [])

    def reasons(self) -> List[str]:
        return self.blocked + self.fixable

    def __repr__(self):  # pragma: no cover — sólo para el log
        return (f"Verdict({self.key}, send={self.send}, fixable={self.fixable}, "
                f"blocked={self.blocked}, waiting={self.waiting})")


def judge(today: dt.date, keys: Sequence[str], *, state: dict,
          upstream_held: Optional[Dict[str, str]] = None,
          visual=visual_review, tableau=tableau_status,
          short=None, repulling=None,
          verbose: bool = True) -> Dict[str, Verdict]:
    """Revisa a cada capitán de `keys` y devuelve su veredicto.

    La revisión visual se guarda por huella del .eml en `state['visual']`: el
    chequeo corre cada 15 minutos y el mismo draft no se vuelve a mandar a la API.
    Un draft re-armado cambia de huella y se revisa de nuevo."""
    stale, recovered, sources = tableau(today)
    deadline = past_tableau_deadline(today)
    shortfalls = (short or board_shortfalls)(today)
    short_held = set(state.setdefault("short_held", []))
    # Only asked when a held captain's section just came in: a re-pull fills the
    # section first and the captains' own blocks last (see board_repull).
    asked: List[bool] = []

    def _mid_pull() -> bool:      # one queue read per check, not per captain
        if not asked:
            asked.append((repulling or _board_repulling)(state))
        return asked[0]
    vis_cache = state.setdefault("visual", {})
    rebuilt = state.setdefault("rebuilds", {})
    tableau_rebuilt = set(state.setdefault("tableau_rebuilt", []))
    flagged = state.setdefault("visual_flagged", {})
    out: Dict[str, Verdict] = {}
    to_look: List[str] = []
    for key in keys:
        v = Verdict(key)
        out[key] = v
        cap = config.BY_KEY.get(key)
        eid = TRACKER_FOR_FLAVOR.get(cap.flavor if cap else "", "")

        # --- Tableau -------------------------------------------------------
        late = ([f"Tableau not updated: the `{eid.split(':')[-1]}` tracker is "
                 f"still behind ({stale[eid][:120]})"] if eid in stale else [])
        late += [f"Tableau not updated: {s}" for s in sources]
        if late:
            # Atrasado no frena (ver TABLEAU_DEADLINE): espera, y al corte se
            # re-arma una vez con lo que haya. Ya re-armado al corte, sigue.
            if not deadline:
                v.waiting.extend(late)
            elif key not in tableau_rebuilt:
                v.fixable.append(TABLEAU_DEADLINE_REBUILD)
        elif (eid in recovered and key not in tableau_rebuilt
              and caught_up_after_build(today, key)):
            # El tracker se puso al día DESPUÉS de la mañana: el draft se armó
            # con el dato viejo. Se re-arma una vez con el nuevo.
            v.fixable.append(TABLEAU_CAUGHT_UP)
        # --- números completos (Eve 2026-12-08) ----------------------------
        half = _short_for(cap.flavor if cap else "", shortfalls)
        if half:
            # Avisa EN EL MOMENTO (Eve 2026-12-08: "me tiene que avisar en el
            # momento, no a las 12 CT"); a las 12:00 CT, si sigue a medias, un
            # segundo aviso. El texto no lleva los números a propósito: el aviso
            # se marca por su texto, y un board que pasa de 8 a 15 no tiene que
            # volver a avisar — solo el corte de las 12.
            sec = FLAVOR_SECTION.get(cap.flavor if cap else "", "")
            when = " — still incomplete at 12:00 CT" if deadline else ""
            v.blocked.append(f"Tableau numbers incomplete: {sec} on the board "
                             f"is under half of the same day last week{when}")
            short_held.add(key)
        elif key in short_held and _mid_pull():
            v.waiting.append("the board is still being re-pulled")
        elif key in short_held:
            # Se completó DESPUÉS de armar: el draft tiene el dato a medias.
            v.fixable.append(HOLIDAY_REBUILD if is_holiday(today)
                             else BOARD_CAUGHT_UP)
            short_held.discard(key)
        if upstream_held and key in upstream_held:
            v.blocked.append(upstream_held[key])
        state["short_held"] = sorted(short_held)
        if v.blocked or v.waiting or TABLEAU_DEADLINE_REBUILD in v.fixable:
            continue          # no tiene sentido mirarlo: no puede salir igual

        # --- el .eml -------------------------------------------------------
        struct = structural_issues(today, key)
        if struct:
            (v.blocked if rebuilt.get(key, 0) >= MAX_REBUILDS
             else v.fixable).extend(struct)
            continue
        if v.fixable:
            continue          # se va a re-armar igual; mirar ahora es gastar

        to_look.append(key)

    # --- la revision visual, en paralelo ---------------------------------------
    # Quince capitanes de a uno son ~15 minutos de API; de a cuatro, ~4. Lo que
    # ya se miro con la misma huella sale del cache sin llamar a nadie.
    shas = {k: eml_sha(today, k) for k in to_look}
    need = [k for k in to_look
            if not ((vis_cache.get(k) or {}).get("sha") == shas[k]
                    and (vis_cache.get(k) or {}).get("prompt") == PROMPT_ID
                    and "result" in (vis_cache.get(k) or {}))]
    results: Dict[str, object] = {}
    if need:
        from concurrent.futures import ThreadPoolExecutor

        def _one(k):
            try:
                prior = flagged.get(k) or []
                return k, (visual(today, k, prior=prior) if prior
                           else visual(today, k))
            except Exception as e:  # noqa: BLE001 - falla cerrado
                return k, e
        with ThreadPoolExecutor(max_workers=min(4, len(need))) as pool:
            for k, res in pool.map(_one, need):
                results[k] = res
                if not isinstance(res, Exception):
                    vis_cache[k] = {"sha": shas[k], "prompt": PROMPT_ID,
                                    "result": res,
                                    "at": dt.datetime.now().isoformat(
                                        timespec="minutes")}
    for key in to_look:
        v = out[key]
        res = results.get(key, (vis_cache.get(key) or {}).get("result"))
        if isinstance(res, Exception) or not isinstance(res, dict):
            v.blocked.append(f"could not run the visual check "
                             f"({type(res).__name__}: {str(res)[:400]})")
            continue
        issues = res.get("issues") or []
        v.minor = [_issue_line(i) for i in issues if i.get("severity") != "blocker"]
        bad = [_issue_line(i) for i in issues if i.get("severity") == "blocker"]
        if bad:
            (v.blocked if rebuilt.get(key, 0) >= MAX_REBUILDS
             else v.fixable).extend(bad)
            flagged[key] = list(dict.fromkeys((flagged.get(key) or []) + bad))
    if verbose:
        for k, v in out.items():
            print(f"  auto-check {k}: "
                  + ("OK" if v.send else
                     f"{'ESPERA TABLEAU' if v.waiting and not v.blocked else 'RE-ARMAR' if v.fixable and not v.blocked else 'FRENADO'}"
                     f" — {'; '.join(v.reasons())}"), flush=True)
    return out


def needs_fresh_knocks(reasons: Sequence[str]) -> bool:
    """¿Alguno de los motivos es un tablero de Knocks que no se capturó?

    El manifiesto de knock_dispo_images guarda las fallas del día como "sin
    imagen" y un re-armado normal lo REUSA: vuelve a armar el mismo hueco. El
    11/10 la sesión de ownerville estuvo tomada los 30 min del armado, Colten
    salió sin ningún Daily Knocks y el re-armado automático (y uno a mano)
    repitió la falla — quedó frenado todo el día."""
    return any(r.startswith("missing section:") and "knock" in r.lower()
               for r in reasons)


def rebuild(today: dt.date, keys: Sequence[str], *,
            fresh_knocks: bool = False) -> int:
    """Re-arma esos capitanes. run.py --dry-run re-sella solo el PDF de revisión
    (refresh_stale_blocks), así que el link que ya está en el hilo muestra la
    versión nueva y el envío no se niega por huella distinta.

    `fresh_knocks` = vuelve a bajar los tableros de Knocks en vez de reusar la
    captura de la mañana (ver needs_fresh_knocks)."""
    cmd = [sys.executable, "-u", "-m", "automations.captainship_drafts.run",
           "--dry-run", "--only", ",".join(keys), "--date", today.isoformat()]
    if fresh_knocks:
        cmd.append("--fresh-knocks")
    print(f"→ {' '.join(cmd)}", flush=True)
    return subprocess.call(cmd)


# --------------------------------------------------------------------------
# avisos
# --------------------------------------------------------------------------
def _short(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


def same_reasons(held: Dict[str, Sequence[str]]
                 ) -> List[Tuple[List[str], List[str]]]:
    """Agrupa a los frenados que fallaron por LO MISMO: [(claves, motivos)].

    Eve 2026-10-13: el 10/12 ocho capitanes frenaron por dos motivos (tracker
    B2B y tracker NDS atrasados) y el canal tuvo la misma nota ocho veces —
    "es un loquero leer la misma nota veinte veces". Un grupo = una nota con
    los afectados. Mantiene el orden en que llegaron."""
    groups: Dict[Tuple[str, ...], List[str]] = {}
    for k, reasons in held.items():
        groups.setdefault(tuple(reasons), []).append(k)
    return [(keys, list(reasons)) for reasons, keys in groups.items()]


def who_line(headings: Sequence[str]) -> str:
    """"B2B: Carlos, Eveliz · NDS: Khalil" — los encabezados "Programa — Nombre"
    juntados por programa, para no repetir "B2B —" cinco veces."""
    by_prog: Dict[str, List[str]] = {}
    for h in headings:
        prog, sep, name = h.partition(" — ")
        if sep:
            by_prog.setdefault(prog, []).append(name)
        else:
            by_prog.setdefault("", []).append(h)
    return " · ".join((f"{p}: " if p else "") + ", ".join(ns)
                      for p, ns in by_prog.items())


def hold_text(heading: str, reasons: Sequence[str], mentions: str,
              rebuilt: bool, *, many: int = 0) -> str:
    # Una viñeta por sección: varios motivos de la misma caja van juntos, no
    # repitiendo "5. New Internet Ongoing Churn Metrics:" en cada línea.
    by_sec: Dict[str, List[str]] = {}
    for r in reasons:
        sec, sep, prob = r.partition(": ")
        if not sep:
            sec, prob = "", r
        by_sec.setdefault(sec, []).append(prob)
    bullets = [f"• {sec + ': ' if sec else ''}{'; '.join(probs)}"
               for sec, probs in by_sec.items()]
    # CORTO (Eve, 2026-10-08): "held / Rebuilt once, still wrong / fix +
    # rebuild (same link)" no se entendía — parecía que ya estaba arreglado.
    tail = "Already rebuilt, still the same. " if rebuilt else ""
    if many:
        # Una nota para varios: cada uno tiene su propio link (el ✅ va ahí).
        return (f"{mentions} ⚠️ *{heading}* — {many} NOT sent, same reason:\n"
                + "\n".join(bullets)
                + f"\n_{tail}✅ each one's link above to send it anyway._")
    return (f"{mentions} ⚠️ *{heading}* — NOT sent:\n" + "\n".join(bullets)
            + f"\n_{tail}✅ the link above to send it anyway._")


def heals_itself(reasons: Sequence[str]) -> bool:
    """Held ONLY because the board is half loaded, before the 12:00 CT cutoff:
    board_repull is on it, so nobody is needed yet."""
    from automations.captainship_drafts import board_repull
    return bool(reasons) and all(
        r.startswith(board_repull.REASON) and "12:00 CT" not in r
        for r in reasons)


def alert_corrections(today: dt.date, held: Dict[str, Tuple[str, List[str], bool]],
                      *, dry_run: bool = False) -> None:
    """El mismo aviso, en #claudecorrections-and-requests, en UN hilo por día.

    `held` = {clave: (encabezado, motivos, necesita_persona)}. El primer aviso
    del día abre el hilo con todos los que fallaron en esa pasada; los que caen
    después se suman al MISMO hilo (incident_thread nombra los `subjects` que
    todavía no nombró) — nunca un post nuevo por capitán."""
    if not held:
        return
    try:
        from automations.shared import incident_thread as it
        d = email_build.reported_date(today)
        # UNA viñeta por motivo con los afectados, no una por capitán con el
        # mismo motivo copiado (Eve 2026-10-13, ver same_reasons).
        lines = []
        for keys, reasons in same_reasons({k: r for k, (_h, r, _nh)
                                           in held.items()}):
            lines.append("• " + "; ".join(reasons))
            lines.append(f"    _Affected ({len(keys)}):_ "
                         + who_line([held[k][0] for k in keys]))
        all_tableau = all(r.startswith("Tableau not updated")
                          for _h, rs, _nh in held.values() for r in rs)
        half = all(heals_itself(rs) for _h, rs, _nh in held.values())
        fix = ("*Nothing to re-run:* Tableau is behind. They rebuild and send "
               "on their own once the extract loads."
               if all_tableau else
               "*Nothing to do yet:* Lucy re-pulls the board on her own until "
               "12:00 CT, and these rebuild and send once the numbers are in. "
               "If they are still short at 12:00 CT, this thread says so."
               if half else
               "*To fix it, ON LUCY 3:* `lucy rerun captainship_drafts --only "
               "<captain> --dry-run` (rebuilds and re-seals the same link); the "
               "15-minute check reviews it again and sends it if it comes out "
               "clean. If it is Tableau being behind, there is nothing to re-run "
               "until the extract loads — it rebuilds on its own once it does.")
        lines += [
            "",
            "*What this means:* these captains' reports were NOT sent "
            "automatically; every other captain's was. Each one's link is in "
            "today's thread in #revision-emails — a ✅ there sends it as is.",
            fix,
        ]
        subjects = [h for h, _r, _nh in held.values()]
        it.open_or_followup(
            key=incident_key(today),
            title=(f"✉️ *Captainship Reports {d.month}/{d.day}* — "
                   f"{len(held)} not sent automatically"),
            body=lines, subjects=subjects, day=today,
            label="Captainship Reports (auto-send)",
            needs_human=any(nh for _h, _r, nh in held.values()),
            dry_run=dry_run)
        _mark_alerted(today)
    except Exception as e:  # noqa: BLE001 — un aviso nunca tumba el chequeo
        print(f"  (aviso a corrections salteado: {e})", flush=True)


def _alerted_marker(today: dt.date) -> Path:
    return STATE_DIR / f"{today.isoformat()}.alerted"


def _mark_alerted(today: dt.date) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        _alerted_marker(today).write_text(dt.datetime.now().isoformat(),
                                          encoding="utf-8")
    except OSError:
        pass


def close_incident(today: dt.date) -> None:
    """Todos salieron (solos o con ✅): cerrar el hilo del día en corrections.
    Sólo pregunta a Slack si esta máquina abrió uno hoy.

    Also closes an EARLIER day's thread this machine left open: a day whose
    held reports were never sent is replaced by today's full send, and nobody
    re-sends a stale day. Before this, 10/15's thread was still open on 10/19
    after three later days went out (Megan 2026-10-19)."""
    try:
        from automations.shared import incident_thread as it
    except Exception as e:  # noqa: BLE001
        print(f"  (no pude cerrar el hilo de corrections: {e})", flush=True)
        return
    for marker in sorted(STATE_DIR.glob("*.alerted")):
        try:
            mday = dt.date.fromisoformat(marker.stem)
        except ValueError:
            continue
        if mday > today:
            continue
        detail = ("_The held reports went out._" if mday == today else
                  f"_Superseded: every captain's {today.month}/{today.day} "
                  "report went out. The older held copies were not re-sent — "
                  "they would be stale._")
        try:
            if it.ensure_closed(incident_key(mday),
                                what="*Captainship Reports* — every captain is out",
                                detail=detail):
                marker.unlink()
        except Exception as e:  # noqa: BLE001
            print(f"  (no pude cerrar el hilo de corrections: {e})", flush=True)
