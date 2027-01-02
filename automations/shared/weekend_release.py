"""Sábado y domingo los gates de revisión se abren SOLOS — si el día está limpio.

Eve 2026-08-12: "sábados y domingos los reportes, armado de drafts y envíos
corran sin el gate de revisión, ya que no hay nada que los revise… a no ser que
algo lance una alerta o quede incompleto o falle".

El gate normal es: Lucy postea el link del borrador en #revision-emails y el ✅
de Evelyn es lo que dispara el envío. Los fines de semana no hay nadie
mirando el canal, así que el ✅ nunca llega y el correo simplemente no sale —
un reporte que se armó bien y se murió esperando a alguien. Este módulo es la
excepción: **el sábado y el domingo, un día limpio se aprueba solo.**

QUÉ CUENTA COMO "LIMPIO" — y por qué se lee del estado del día y no del gate.

El único lugar que sabe si el reporte de hoy salió bien es el estado del
orquestador (`output/day_state/<fecha>.json`), el mismo que alimenta las alertas
de falla. Un día limpio, para un correo dado, es:

  • el propio job del borrador y TODA su cadena de dependencias en `DONE`
    (transitiva: el correo de captainship depende de los drafts, que dependen de
    sus 8 módulos de métricas — si uno quedó a medias, el borrador salió con un
    hueco y nadie lo miró);
  • ninguno de esos ids en `failure_alerts_sent`, la lista de los que ya
    dispararon una alerta hoy;
  • y el archivo del día TIENE que existir y nombrarlos. Si no puedo probar que
    el día está limpio, no está limpio.

Esa última regla es el corazón del módulo: **falla cerrado**. Un readiness hold
no deja rastro ([[project_readiness-hold-leaves-no-trace]]) y un reporte que
nunca corrió no falla — los dos se leen igual que un día bueno si uno se fija
sólo en "¿hubo error?". Preguntando al revés ("¿está TODO en DONE?") los dos
casos caen del lado seguro: no se auto-envía, y el gate sigue esperando un ✅
como cualquier otro día.

Lo que NO bloquea: una falla en un reporte de otra rama (mobrium, un breakdown).
Si bloqueara cualquier falla del día, un solo módulo flojo dejaría sin correo
todos los fines de semana, que es justo lo que esto viene a arreglar.

EL SILENCIO TAMBIÉN AVISA. Cuando el día NO está limpio el gate no se queda
callado: deja UNA nota en el hilo diciendo qué lo frenó y etiqueta a los
aprobadores. Un sábado sin correo y sin mensaje se lee igual que un sábado que
salió bien, y eso se descubre el lunes.
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Callable, Iterable, List, Optional, Sequence, Set, Tuple
from zoneinfo import ZoneInfo

CENTRAL = ZoneInfo("America/Chicago")   # [[project_central-time-for-texas-reports]]
WEEKEND = {5, 6}                        # sábado, domingo (Python weekday())

# DÍAS HÁBILES SUELTOS QUE SE COMPORTAN COMO UN SÁBADO. Mismo motivo, misma
# regla, mismo "día limpio": no hay nadie para poner el ✅, así que un día sin
# fallas se manda solo. Se listan por FECHA EXACTA a propósito — una fecha que
# ya pasó no puede volver a abrir un gate, así que una entrada vieja es inerte
# y no hay que acordarse de sacarla. Un rango o un "los viernes" sí podría.
#
# Poner una fecha acá NO relaja nada más: `day_is_clean` es idéntico, así que
# una falla, un módulo que no llegó o un entregable incompleto siguen frenando
# el envío y dejando la nota en el hilo.
NO_REVIEW_DAYS: Set[dt.date] = {
    dt.date(2026, 9, 4),   # viernes: día libre de Eve (pedido 2026-09-03)
}

# DÍAS DE VIAJE: sin revisores Y con la vara más baja. Eve 2026-10-13: "el
# jueves y viernes 15 y 16 de octubre vamos a estar de viaje laboral… que se
# envíen solos, a no ser que presenten alguna falla masiva o sean reportes cuya
# falla afecte a cómo se vea el reporte al día siguiente; si es una falla que al
# otro día se ve corregida, podemos pasarla por alto".
#
# Qué cambia respecto de un sábado, y solo para reportes DIARIOS:
#   • una falla o un faltante AGUAS ARRIBA ya no frena — el board de mañana se
#     rehace entero y la tapa; el correo sale y el motivo nombra lo que se pasó
#     por alto, así queda escrito en el hilo;
#   • salvo que sea MASIVA: la mitad o más de lo de arriba roto (con al menos
#     2), o sea un correo armado casi sin datos frescos.
# Lo que NO cambia: el entregable propio (`verify()` / la pierna propia) tiene
# que estar completo, y sin estado del día no se manda. `strict=True` deja la
# regla de siempre para un gate que la necesite. Los boletines semanales (DD y
# Override) NO pasan por acá: tienen su propio `auto_approval`, y ahí un hueco
# tampoco frena — Eve lo backfillea en la tab manual la semana siguiente.
TRAVEL_DAYS: Set[dt.date] = {
    dt.date(2026, 10, 15),  # jueves: viaje laboral
    dt.date(2026, 10, 16),  # viernes: viaje laboral
}
NO_REVIEW_DAYS |= TRAVEL_DAYS

# Perilla de apagado, para volver al gate manual los 7 días sin tocar los gates.
ENABLED = True

# Quién figura como "aprobador" cuando el día se libera solo. Va al mismo lugar
# donde iría el nombre de Evelyn, así el hilo dice quién lo soltó.
AUTO_ID = "auto-weekend"
AUTO_WHO = "envío automático (día sin revisores)"

# Marcador de la nota que se deja cuando el fin de semana NO se auto-envía.
# Igual que SENT_MARK / CLOSED_MARK: es lo que hace que se diga UNA sola vez,
# aunque el watcher pase cada 15 minutos.
HELD_MARK = "Weekend auto-send held"

DONE = "DONE"
SKIPPED = "SKIPPED"

# UNA FALLA DE VERDAD. Eve 2026-08-21: "esos tres reportes se tienen que enviar
# solos, a no ser que presenten una falla en la corrida directamente (por ej que
# algun reporte de los captainship drafts no se haya completado o no se vea en
# el correo)". Estos estados son exactamente eso -- el trabajo corrio y salio
# mal, o quedo a medias, o alguien lo paro. Frenan siempre, esten donde esten
# en la cadena.
HARD_FAIL = {
    "FAILED",                 # errored durante la corrida
    "INCOMPLETE",             # exit 0 pero el verify encontro blancos
    "BLOCKED_SESSION",        # la sesion murio y nunca volvio: no hay dato
    "HALTED_FOR_FIX",         # lo paro una persona
    "MANUAL_PENDING_UPLOAD",  # falta el archivo de entrada
}

# NO SON UNA FALLA: el trabajo no corrio (todavia, o nunca). Antes frenaban
# igual, y ahi estaba el problema: el sabado 2026-08-15 `captainship_drafts`
# figuraba MISSED_NOT_READY y su review PENDING **con los 12 borradores armados
# igual** -- el agente de las 07:15 los arma si la cadena de la manana no los
# dejo. La anotacion del orquestador decia "no corrio"; el entregable estaba
# entero. Para la propia pierna del reporte eso ya no frena: manda el
# ENTREGABLE, que es lo que Eve mira. Aguas arriba si frenan, porque un modulo
# de metricas que nunca llego es contenido que le falta al correo.
NOT_RUN = {"PENDING", "STILL_TRYING", "MISSED_NOT_READY", SKIPPED}


def is_weekend(today: Optional[dt.date] = None) -> bool:
    """Sábado o domingo, literal. Para preguntar '¿se manda solo?' usá
    `is_auto_send_day`, que además cubre los días sueltos de NO_REVIEW_DAYS."""
    today = today or dt.datetime.now(CENTRAL).date()
    return today.weekday() in WEEKEND


def is_no_review_day(today: Optional[dt.date] = None) -> bool:
    """Un día hábil que Eve avisó que nadie va a revisar."""
    today = today or dt.datetime.now(CENTRAL).date()
    return today in NO_REVIEW_DAYS


def is_travel_day(today: Optional[dt.date] = None) -> bool:
    """Día sin revisores donde una falla que mañana se corrige sola no frena."""
    today = today or dt.datetime.now(CENTRAL).date()
    return today in TRAVEL_DAYS


def _travel_overlooks(today: dt.date, strict: bool, upstream: Sequence[str],
                      bad: Sequence[str]) -> bool:
    """¿Este día de viaje deja pasar estas fallas de aguas arriba?

    Sí, salvo gate semanal (`strict`) o falla masiva: la mitad o más de lo de
    arriba roto, con al menos 2 (un correo casi sin datos frescos)."""
    if strict or not is_travel_day(today) or not bad:
        return False
    massive = len(bad) >= 2 and len(bad) * 2 >= max(len(upstream), 1)
    return not massive


def is_auto_send_day(today: Optional[dt.date] = None) -> bool:
    """¿Hoy el gate puede abrirse solo si el día está limpio?

    LA pregunta que hacen los gates. Se llamaba `is_weekend` y por eso los tres
    gates preguntaban por el calendario cuando lo que querían saber era la
    política — un día libre avisado no es sábado y aun así no tiene revisores."""
    today = today or dt.datetime.now(CENTRAL).date()
    return is_weekend(today) or is_no_review_day(today)


def auto_who(today: Optional[dt.date] = None) -> str:
    """Quién figura como aprobador en el hilo, dicho con precisión. `AUTO_WHO`
    sigue existiendo y es cierto los 7 días; esto nombra el motivo del día."""
    today = today or dt.datetime.now(CENTRAL).date()
    if is_weekend(today):
        return "envío automático de fin de semana (nadie revisa sáb/dom)"
    if is_travel_day(today):
        return (f"envío automático ({today.isoformat()}: viaje, nadie "
                f"revisa)")
    if is_no_review_day(today):
        return (f"envío automático ({today.isoformat()}: día libre avisado, "
                f"nadie revisa)")
    return AUTO_WHO


def day_label(today: Optional[dt.date] = None) -> str:
    """Cómo se nombra el día en el hilo y en el log. Un viernes que dice 'fin de
    semana' hace dudar de si el gate se creyó otra fecha."""
    today = today or dt.datetime.now(CENTRAL).date()
    if is_weekend(today):
        return "fin de semana sin revisores"
    if is_travel_day(today):
        return f"{today.isoformat()} es día de viaje sin revisores"
    if is_no_review_day(today):
        return (f"{today.isoformat()} es día sin revisores "
                f"(avisado de antemano)")
    return f"{today.isoformat()} es día hábil"


def _state(today: dt.date) -> Optional[dict]:
    """El estado del día, leído crudo. NUNCA `load_or_create`: eso escribiría un
    archivo de estado desde el watcher, que no es quien lleva ese registro."""
    from automations.day_orchestrator import state as st
    path = st.STATE_DIR / f"{today.isoformat()}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _healed(rid: str, reports: dict) -> bool:
    """A failed morning run that a later `lucy rerun` finished clean no longer
    stops the mail. `lucy rerun` never touches day_state, so FAILED stays written
    all day (2026-11-01: org_sales_board re-ran clean at 09:40 and the gate kept
    reading FAILED). Only FAILED/INCOMPLETE: a person's stop or a dead session
    stays a hold. Any read problem = not healed = still holds.

    DONE counts too, for the ALERT check: an alert only fires on a terminal
    failure, so a DONE written since then means it recovered
    (2027-01-02: country_sales_board failed 07:31, clean 07:49, and the email was
    still held by the 07:31 alert). Not when that DONE was never verified
    ("ran; ...") or carries no reason at all.

    A report whose verify is not a manifest can name one in `heal_manifest`."""
    rs = reports.get(rid) or {}
    if rs.get("status") == DONE:
        why = str(rs.get("last_reason") or "").strip()
        return bool(why) and not why.startswith("ran;")
    if rs.get("status") not in ("FAILED", "INCOMPLETE"):
        return False
    try:
        from automations.day_orchestrator import registry as reg
        from automations.shared import run_manifest as rm
        r = reg.resolve_report(reg.load_config(), rid)
        verify = (getattr(r, "verify", None) or {}) if r else {}
        if verify.get("type") == "manifest":
            mid = verify.get("report_id") or rid
        else:
            mid = verify.get("heal_manifest")
        if not mid:
            return False
        return rm.healed_since(mid, rs.get("last_attempt_ts"))
    except Exception:  # noqa: BLE001 -- cannot tell: the hold stands
        return False


def dependency_closure(report_ids: Sequence[str]) -> List[str]:
    """Los ids dados MÁS todo lo que dependen, transitivamente.

    Se resuelve contra `schedule_config.json` en cada corrida, no con una lista
    acá: si mañana el correo del board depende de un módulo nuevo, esa
    dependencia entra sola en el chequeo. Lee `raw`, no `cfg.reports`, para que
    una dependencia fuera del scheduler igual aporte SUS dependencias."""
    from automations.day_orchestrator import registry as reg
    try:
        reports = reg.load_config().raw.get("reports", {})
    except Exception:  # noqa: BLE001 — sin config no hay cierre que hacer
        return list(report_ids)
    def resolve(rid: str) -> str:
        """Los gates conocen su reporte por el id de la TARJETA del Hub
        (`country-sales-board-email`) y el orquestador por el del schedule
        (`country_sales_board_email`). Son el mismo trabajo con distinto guión;
        sin esto la cadena quedaba vacía y ningún fin de semana se auto-enviaba."""
        if rid in reports:
            return rid
        twin = rid.replace("-", "_")
        return twin if twin in reports else rid

    seen: Set[str] = set()
    out: List[str] = []
    asked = {resolve(r) for r in report_ids}
    stack = list(asked)
    while stack:
        rid = resolve(stack.pop())
        if rid in seen:
            continue
        seen.add(rid)
        entry = reports.get(rid) or {}
        # `gate_soft`: un paso que MEJORA el correo pero sin el cual el correo
        # sale igual de bien (captainship_board_topoff: sin el, salen los
        # numeros de las 05:20). No entra en la cadena que juzga el gate, pero
        # lo que ESE paso necesita si. Sin esto, un top-off caido freno a todos
        # los capitanes el 2026-10-21: no deja manifest, asi que no se podia
        # acotar a nadie.
        if not (entry.get("gate_soft") and rid not in asked):
            out.append(rid)
        stack.extend(entry.get("depends_on") or [])
        # `after_order_only`: un `after` que es SOLO orden de corrida, no datos.
        # country_sales_board corre despues de org_sales_board porque escriben
        # el mismo libro, pero saca sus numeros de su propio Tableau. Sin esto,
        # Retail JE en blanco (Org INCOMPLETE) freno el correo del Country el
        # 2026-12-11 (Eve: "que tiene que ver el country con JE?").
        order_only = set(entry.get("after_order_only") or [])
        stack.extend(a for a in (entry.get("after") or [])
                     if a not in order_only)
    return out


def _scheduled_today(today: dt.date) -> Set[str]:
    """Ids que el orquestador TIENE que correr hoy, por cadencia."""
    from automations.day_orchestrator import registry as reg
    try:
        cfg = reg.load_config()
        return {r.report_id for r in reg.scheduled_today(cfg, today)}
    except Exception:  # noqa: BLE001
        return set()


def _resolve_ids(ids: Sequence[str]) -> Set[str]:
    """Los ids tal cual Y con guion bajo. Un gate conoce su reporte por el id de
    la TARJETA del Hub (`country-sales-board-email`) y el orquestador por el del
    schedule (`country_sales_board_email`) - mismo trabajo, distinto guion, igual
    que hace `dependency_closure.resolve`."""
    out: Set[str] = set()
    for i in ids:
        out.add(i)
        out.add(i.replace("-", "_"))
    return out


def day_is_clean(report_ids: Sequence[str],
                 today: Optional[dt.date] = None,
                 *,
                 own_ids: Optional[Sequence[str]] = None,
                 verify: Optional[Callable[[], Tuple[bool, str]]] = None,
                 strict: bool = False,
                 excuse: Optional[Callable[[str, dict], bool]] = None
                 ) -> Tuple[bool, str]:
    """Puede este correo salir sin que nadie lo mire? (ok, motivo).

    La regla, en el orden en que se pregunta (Eve 2026-08-21):

      1. Una FALLA REAL en cualquier parte de la cadena frena. Es la unica
         condicion que Eve pidio explicitamente, y la que hizo lo correcto el
         sabado 8/15: `captainship_cancel_rate` estaba FAILED y ese modulo
         alimenta los drafts.
      2. Aguas ARRIBA (todo lo que le da datos al correo) se sigue exigiendo
         DONE. Un modulo de metricas que hoy tocaba y nunca llego es una seccion
         que le falta al correo, aunque nada haya "fallado".
      3. La PROPIA pierna del reporte (`own_ids`) ya no se juzga por su estado
         sino por el ENTREGABLE, via `verify()`. El orquestador puede no haberla
         corrido y el entregable existir igual -- es exactamente lo que pasa con
         los drafts de captainship, que arma el agente de las 07:15.

    `verify` devuelve (ok, motivo) y la escribe cada gate, porque solo el gate
    sabe que es "completo" para SU correo. Sin `verify`, la pierna propia vuelve
    a exigir DONE: un gate que no sepa mirar su entregable no se relaja solo.

    `excuse(rid, fila_del_estado)` = True saca ese job de la cuenta: lo usa el
    gate de los boards cuando lo UNICO que falto es una fuente que ese correo no
    espera (Retail JE vacio, Eve 2026-12-12). Sin `excuse` nada cambia.
    """
    today = today or dt.datetime.now(CENTRAL).date()
    ds = _state(today)
    if ds is None:
        # Sin estado no hay forma de mirar aguas arriba. Es el unico "falla
        # cerrado" que queda, y no se activo ningun fin de semana hasta hoy.
        return False, (f"no hay estado del dia para {today.isoformat()} "
                       f"(output/day_state/) - no puedo revisar la cadena, "
                       f"asi que no se auto-envia")
    reports = ds.get("reports") or {}
    chain = dependency_closure(report_ids)
    own = _resolve_ids(own_ids if own_ids is not None else report_ids)
    if excuse is not None:
        chain = [r for r in chain if not excuse(r, reports.get(r) or {})]
    upstream = [r for r in chain if r not in own]

    # ---- 0. día de viaje: lo de arriba que mañana se rehace no frena ---------
    overlooked = ""
    if is_travel_day(today) and not strict:
        bad_up = [r for r in (blocking_reports(report_ids, today,
                                               own_ids=own_ids,
                                               strict=True) or [])
                  if r not in own]
        if _travel_overlooks(today, strict, upstream, bad_up):
            overlooked = (f" (día de viaje: se pasa por alto "
                          f"{', '.join(bad_up)} — mañana se rehace)")
            chain = [r for r in chain if r not in bad_up]
            upstream = [r for r in upstream if r not in bad_up]

    # ---- 1. una falla de verdad, este donde este -----------------------------
    broken = sorted(f"{r} ({reports[r].get('status')})" for r in chain
                    if (reports.get(r) or {}).get("status") in HARD_FAIL
                    and not _healed(r, reports))
    if broken:
        return False, f"fallo la corrida de: {', '.join(broken)}"
    alerted = sorted(r for r in set(chain) & set(ds.get("failure_alerts_sent")
                                                  or [])
                     if not _healed(r, reports))
    if alerted:
        return False, (f"hoy ya salio una alerta de falla por "
                       f"{', '.join(alerted)}")

    # ---- 2. aguas arriba: sigue haciendo falta DONE --------------------------
    # Una dependencia que HOY no corre no puede ensuciar el dia (el correo del
    # Org board depende de all_campaigns_board, que no corre todos los dias).
    due = _scheduled_today(today)
    missing = sorted(r for r in upstream if r not in reports and r in due)
    if missing:
        return False, (f"hoy tocaba {', '.join(missing)} y el estado del dia no "
                       f"lo registra - sin rastro no hay limpieza que probar")
    pending_up = sorted(f"{r} ({reports[r].get('status')})" for r in upstream
                        if r in reports
                        and reports[r].get("status") not in (DONE, SKIPPED)
                        and not _healed(r, reports))
    if pending_up:
        return False, (f"le falta contenido: {', '.join(pending_up)} no llego a "
                       f"DONE y alimenta este correo")

    # ---- 3. la pierna propia: manda el entregable ----------------------------
    if verify is not None:
        ok, why = verify()
        if not ok:
            return False, f"el reporte no esta completo: {why}"
        return True, f"dia sin fallas y {why}{overlooked}"

    own_bad = sorted(f"{r} ({reports[r].get('status')})" for r in own
                     if r in reports
                     and reports[r].get("status") not in (DONE, SKIPPED))
    if own_bad:
        return False, (f"no esta todo en DONE: {', '.join(own_bad)} "
                       f"(este gate no sabe revisar su entregable)")
    return True, (f"dia limpio: {len(chain)} job(s) sin fallas "
                  f"({', '.join(sorted(chain))}){overlooked}")


def blocking_reports(report_ids: Sequence[str],
                     today: Optional[dt.date] = None,
                     *,
                     own_ids: Optional[Sequence[str]] = None,
                     strict: bool = False
                     ) -> Optional[List[str]]:
    """QUE ids frenan el dia (los mismos que mira `day_is_clean`), o None.

    `day_is_clean` contesta si/no y arma una frase; esto devuelve la lista cruda
    para el que quiera acotar el freno en vez de tragarselo entero — hoy, el
    gate de captainship, que mapea cada id a los capitanes que toca
    (`captainship_drafts.scope`) y manda igual a los que no.

    None = no se puede saber (no hay estado del dia): frenar todo, igual que
    `day_is_clean`. Lista vacia = nada frena por estado; lo que decide entonces
    es `verify()`, que este helper no juzga porque no habla del entregable.
    """
    today = today or dt.datetime.now(CENTRAL).date()
    ds = _state(today)
    if ds is None:
        return None
    reports = ds.get("reports") or {}
    chain = dependency_closure(report_ids)
    own = _resolve_ids(own_ids if own_ids is not None else report_ids)
    upstream = [r for r in chain if r not in own]
    due = _scheduled_today(today)

    out: List[str] = []
    for rid in chain:
        st = (reports.get(rid) or {}).get("status")
        if st in HARD_FAIL and not _healed(rid, reports):
            out.append(rid)
    out.extend(r for r in set(chain) & set(ds.get("failure_alerts_sent") or [])
               if not _healed(r, reports))
    for rid in upstream:
        if rid not in reports:
            if rid in due:
                out.append(rid)
            continue
        if (reports[rid].get("status") not in (DONE, SKIPPED)
                and not _healed(rid, reports)):
            out.append(rid)
    # Orden estable y sin repetidos: un id puede caer por dos motivos a la vez
    # (FAILED y ademas con alerta) y es UN solo reporte que arreglar.
    out = sorted(set(out))
    # Día de viaje: lo de arriba que mañana se rehace deja de frenar (la pierna
    # propia sí sigue frenando). Ver TRAVEL_DAYS.
    bad_up = [r for r in out if r not in own]
    if _travel_overlooks(today, strict, upstream, bad_up):
        out = [r for r in out if r in own]
    return out


def auto_release(report_ids: Sequence[str], today: Optional[dt.date] = None,
                 *, enabled: bool = True,
                 own_ids: Optional[Sequence[str]] = None,
                 verify: Optional[Callable[[], Tuple[bool, str]]] = None,
                 strict: bool = False) -> Tuple[bool, str]:
    """¿Se libera solo? (ok, motivo). `strict` = reporte semanal: en un día de
    viaje no se relaja nada (ver TRAVEL_DAYS). El motivo se imprime SIEMPRE — un día que
    no se auto-envía tiene que decir por qué, en el log y en el hilo."""
    today = today or dt.datetime.now(CENTRAL).date()
    if not (enabled and ENABLED):
        return False, "auto-envío sin revisores desactivado (--no-auto)"
    if not is_auto_send_day(today):
        return False, (f"{today.isoformat()} es "
                       f"{today.strftime('%A').lower()}: día hábil, el ✅ manda")
    ok, why = day_is_clean(report_ids, today, own_ids=own_ids,
                           verify=verify, strict=strict)
    label = day_label(today)
    if not ok:
        return False, f"{label}, pero {why}"
    return True, f"{label} y {why}"


def held_note(reason: str, what: str,
              today: Optional[dt.date] = None) -> str:
    """El texto de la nota que se deja cuando el día NO libera solo."""
    today = today or dt.datetime.now(CENTRAL).date()
    when = ("hoy es fin de semana" if is_weekend(today)
            else f"hoy ({today.isoformat()}) no hay revisores (viaje)"
            if is_travel_day(today)
            else f"hoy ({today.isoformat()}) no hay revisores")
    # EL MOTIVO YA VIENE CON EL DÍA PUESTO. Los tres gates le pasan acá el `why`
    # de `auto_release`, que lo arma como "<day_label>, pero <motivo>" — y esta
    # nota abre diciendo lo mismo, así que salía «hoy es fin de semana y X se
    # habría enviado solo, pero fin de semana sin revisores, pero …» (visto el
    # 2026-09-20). Se saca ese prefijo si está; un motivo escrito a mano no se
    # toca.
    prefix = f"{day_label(today)}, pero "
    if reason.startswith(prefix):
        reason = reason[len(prefix):]
    return (f"— {HELD_MARK}: {when} y {what} se habría enviado "
            f"solo, pero {reason}. Queda esperando un ✅ como cualquier otro "
            f"día; si está bien, aprobalo y sale.")
