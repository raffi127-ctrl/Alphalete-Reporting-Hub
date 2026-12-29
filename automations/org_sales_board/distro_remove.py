"""Take a rep OFF the Contacts groups that mail them a board they left.

The other half of the two-week zero rule ([[roster_remove]]): a rep removed from
the board must stop receiving the report that no longer lists them. There are
THREE places a name lives, and fixing one does nothing for the others:

  1. the board rows            → org_sales_board.roster_remove
  2. the code fallback lists   → captainship_drafts.config.RECIPIENTS,
                                 scheduled_6_days_out.email_send.RECIPIENTS,
                                 org_sales_board/distro_fallback.json
  3. the LIVE Contacts group   → this module

(2) is not cosmetic: `captainship_drafts.seed_groups` REBUILDS a group from
`RECIPIENTS`, so a name left in code walks back into the group the next time it
runs — the Jeremiah Minor / Ethan McKendree pattern.
[[project_seed-groups-undoes-manual-contact-removals]]

MEMBERSHIP IS PER PERSON, NOT PER ADDRESS. One contact card can carry two
addresses (Benjamin Burden holds a gmail AND a bgsu.edu), and the group holds the
PERSON. So a target is matched on person identity — any of the card's emails, or
its display name — and the whole membership goes. Display names drift from the
board's spelling ("Edgar Munoz II" in Contacts vs "Edgar Muniz II" on the board),
which is why an address is the safer key and the name is only a fallback.

REMOVES FROM THE GROUP, KEEPS THE CONTACT. `remove_members` unlinks membership;
nobody's contact card is deleted.

TWO TOKENS. The plan reads through the read-ONLY contacts token every machine
has; --apply needs the read-write one, which is a one-time interactive consent
per account and therefore cannot be granted from an unattended runner:

    python -m automations.fiber_owners_distro.contacts_write \
        --authorize --account alphaletereporting@gmail.com

    python -m automations.org_sales_board.distro_remove              # plan
    python -m automations.org_sales_board.distro_remove --apply      # write
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ACCOUNT = "alphaletereporting@gmail.com"

# Who comes off which group — the 2026-08-19 two-week-zero batch. Emails are the
# key; the name is what gets printed and the fallback match. Ronald Dawson and
# Jimmy Bonilla are on NO distro (checked live 2026-08-19), so they aren't here.
#
# ⚠ "Raf's Captain Team" and "Carlos' Captain Team" are SHARED with the Org Sales
# Board email (captainship_drafts.distro.GROUPS), so a removal there also stops
# the org board mail. Correct for this batch — none of them has a board row left.
REMOVALS: dict = {
    "Alphalete Org Owners": [
        ("Cinthya Reyes", "cinthyareyes093@gmail.com"),
        ("Benjamin Burden", "benjaminburden02@gmail.com"),   # also burdenb@bgsu.edu
        ("David Martinez", "martinez699341@gmail.com"),
        # 2026-08-19 (Eve): Paola Rodriguez comes off EVERY report, so both of
        # her distros go, not just the board's. Her second card
        # (rpaola17@icloud.com) is on no group, so it needs no entry.
        ("Paola Rodriguez", "rpaola205@gmail.com"),
        # 2026-09-15 (Eve), regla de dos semanas: Ana Griffin, 0 en WE 09.13 y
        # WE 09.06 en los dos retail de ALPHALETE ORG. Este grupo es el correo
        # del Org Sales Board Y el Override Bulletin — Eve confirmo sacarla igual.
        # Sale tambien de distro_fallback.json.
        ("Ana Griffin", "griffinana313@gmail.com"),
        # 2026-10-06 (Eve), regla de dos semanas: Brandon Stallkamp, 0 en WE 10.04
        # y WE 09.27 en Retail JE. Eve confirmo sacarlo aunque deja de recibir
        # el Override Bulletin. Sale tambien de distro_fallback.json.
        ("Brandon Stallkamp", "bstallkamp10@gmail.com"),
        # 2026-12-07 (Eve, pedido de Maud), regla de dos semanas: Alex Nicholas,
        # 0 en WE 11.22 y WE 11.29 en Retail JE. Sale tambien de
        # distro_fallback.json. Mark Anthony Ergino salio el mismo dia pero no
        # estaba en ningun grupo.
        ("Alex Nicholas", "agnbusinessnetwork@gmail.com"),
        # 2026-12-09 (Raf + Maud, mail "Alphalete Org Sales Board 12/8"): Hayden
        # Wilson "used to be an owner, just need to remove him from the distro".
        # Termino 12/6 como rep de Raf. Sale tambien de distro_fallback.json.
        ("Hayden Wilson", "haywilson403838@gmail.com"),
    ],
    # Owners Call Reminder's distro — no code fallback, the live group is it.
    "Org. Call Invite": [
        ("Paola Rodriguez", "rpaola205@gmail.com"),          # 2026-08-19
        # 2026-08-31 (Eveliz, por mail): "We can remove Lizette from all emails
        # from Rafs database moving forward" — amplía la baja del 2026-08-24, que
        # entonces era SÓLO de la capitanía de Eveliz. Entró a este grupo ese
        # mismo día con la org de Colten (está en el Org Tree como
        # "Lizette Ruiz-Conejo") y volvió a salir. Sigue en
        # leaders_call.COLTEN_ORG a propósito: el deck de reconocimiento no es un
        # mail y sacarla de ahí borraría a sus reps del reconocimiento — decisión
        # de Eve, no de esta baja.
        ("Lizette Ruiz", "lizetteruiz0510@gmail.com"),
    ],
    "Raf's Captain Team": [
        ("Edgar Muniz II", "edgarmuniz2020@icloud.com"),     # "Edgar Munoz II" in Contacts
        ("Benjamin Burden", "benjaminburden02@gmail.com"),
        # 2026-08-20 (Eve): Steve McElwee is not in Rafael's captainship at all
        # — a different reason from the two-week zero rule above, same removal.
        # His rows came off the board and off Rafael's six metrics tabs the
        # same day, and Tableau is pinned in shared/captainship_pins.
        # His card is on ONE other group, "ATT Fiber Owners", which STAYS: he
        # is still a real ATT fiber ICD, just not one of Raf's.
        ("Steve McElwee", "mcelwee.steve95@gmail.com"),
    ],
    "Wayne's Captain Team": [
        ("Mason Davis", "mason.d.management@gmail.com"),
        # 2026-12-08 (Eve), regla de dos semanas: 0 en WE 11.29 y 12.06 en las
        # dos cajas fiber de Wayne. Sale tambien de captainship_drafts RECIPIENTS.
        # Steven Rogers (Pat, misma fecha) no estaba en el grupo de Pat; queda
        # en "ATT Fiber Owners" (sigue siendo ICD fiber).
        ("Steven Sykes", "sykes.meridian@gmail.com"),
    ],
    "Starr's Captainship": [
        # 2026-12-18 (Eve): JC Pascual, oficina 22976 cerrada, sin mails.
        ("JC Pascual", "jpascual@elevaremanagementinc.com"),
        ("Jason Strid", "jason.vyzahinc@gmail.com"),
        # 2026-08-25 (Eve): two-week zero rule — WE 08.23 and WE 08.16 at 0
        # in BOTH of Starr's fiber boxes. Kobe Cireus flagged the same day
        # stays: he is still selling Fiber - All Units.
        ("William Sassenberg", "William@optimabusinessmgmt.com"),
        # 2026-11-05 (Starr): Juan Botero Berrio sale de su capitania (no es la
        # regla de dos semanas). Sus otros grupos quedan: sigue siendo ICD.
        ("Juan Botero Berrio", "juanbotero0120@gmail.com"),
    ],
    # 2026-09-09 (Eve): "she is shut down" — la oficina 23576 (Illumane, Inc.)
    # de Kimberly Rodriguez cerró, que es por qué AppStream venía rechazándola
    # desde el 09-02. NO es la regla de dos semanas: al 09-09 seguía vendiendo
    # (Order Log, última orden 09-07). Eve pidió expresamente sacarla del distro
    # AHORA y dejarla en los REPORTES hasta que alguien pida la baja o cumpla
    # las dos semanas en cero — así que esta entrada va sola: ni roster_remove,
    # ni captain_gate.EXCLUDE, ni hide/skip del focus report todavía.
    # Este grupo NO es compartido, así que la baja llega sólo al correo de Chan.
    # Queda anotada en la tab 'Terminated ICDs' del AUTOMATION MASTER.
    "Chan's Captainship": [
        ("Kimberly Rodriguez", "kimberlyatt458@gmail.com"),
        # 2026-09-14 (Eve): Eric Martinez, "shut down" (oficina 20721, Spartan
        # Capital). Mismo caso que Kimberly: sin mails, pero SIGUE en los
        # reportes hasta que deje de vender. Su direccion ya habia salido de
        # config.RECIPIENTS["chan"] el 2026-09-10, pero el grupo vivo nunca se
        # limpio (lo detecto `run --distro-check`). Sale tambien de
        # "ATT Fiber Owners" y "Aug Owner Showdown", sus otros dos grupos.
        ("Eric Martinez", "ericdmartinez222@gmail.com"),
        # 2026-10-23 (Eve): Ja Mosley, oficina 23882 (Envision Collective)
        # cerrada — 0 ventas WE 10.11 / 10.18 y se fue el Office Access de
        # ownerville. Sus filas salieron del board el mismo dia (roster_remove)
        # y su mail de config.RECIPIENTS["chan"]. Sale tambien de
        # "ATT Fiber Owners" + fiber_owners_distro/excludes.json.
        ("Ja Mosley", "jamosleybiz@gmail.com"),
        # 2026-12-10 (Sahil por mail; Eve "si, sacalo"): Sam Park pasa de Chan
        # a Sahil. Sale de este grupo y entra a "Sahil's Captainship" (hecho a
        # mano ese dia). Sigue en "ATT Fiber Owners": es ICD fiber (21805).
        ("Sam Park", "samjpark1497@gmail.com"),
    ],
    # 2026-11-24 (Blake, por mail): "Can Alex Roberts be removed from my
    # captainship and from these emails?" Sale de config.RECIPIENTS["blake"]
    # tambien. Sus otros grupos quedan: sigue siendo ICD (oficina 17274).
    "Blake's Captainship": [
        ("Alex Roberts", "robertsalexc14@gmail.com"),
        # 2026-12-14 (Eve): pasan a "Jamis' Captainship", capitania nueva.
        ("Jamis Garay", "jamisgaray18@gmail.com"),
        ("Ben Krownbell", "krownbellbenjamin@gmail.com"),
        # 2026-12-16 (Eve), regla de dos semanas: Derrick Marble (B2B - All
        # Units, cero en WE 12.13 y WE 12.06). Sale de RECIPIENTS["blake"].
        ("Derrick Marble", "derrick.marble@marbleconsulting.co"),
    ],
    # 2026-11-25 (Jairo, por mail): "can we remove Isaac Amish". Sale de
    # config.RECIPIENTS["jairo"] tambien.
    "Jairo's Captainship": [
        ("Isaac Amissah", "amissolutions7@gmail.com"),
    ],
    # 2026-09-14 (Eve): Eric Martinez, ver "Chan's Captainship". Su segunda
    # tarjeta (sin nombre, la misma direccion) no esta en ningun grupo.
    "Aug Owner Showdown": [
        # 2026-12-18 (Eve): JC Pascual, oficina 22976 cerrada, sin mails.
        ("JC Pascual", "jpascual@elevaremanagementinc.com"),
        ("Eric Martinez", "ericdmartinez222@gmail.com"),
        # 2026-09-14 (Eve): Kimberly Rodriguez, mismo caso (shut down 2026-09-09);
        # en el 9/9 solo habia salido de Chan's. Su tarjeta aca se llama "Kim
        # Rodriguez"; la segunda (sin nombre) no esta en ningun grupo.
        ("Kimberly Rodriguez", "kimberlyatt458@gmail.com"),
    ],
    "Tony's Captainship": [
        ("Melik El Jaiez", "melikeljaiez@yahoo.com"),        # no display name on the card
        ("Aden Berhane", "berhaneaden3@gmail.com"),
        # 2026-09-15 (Eve): Kobe Cireus sale de la capitania de Tony. Sale
        # tambien de config.RECIPIENTS["tony"] (seed_groups reconstruye desde ahi).
        ("Kobe Cireus", "kcireus@gmail.com"),
        # 2026-11-30 (Tony): Jay Turnage sale, vende Spectrum. Sigue siendo ICD.
        ("Jay Turnage", "clearviewc.inc@gmail.com"),
    ],
    "Carlos' Captain Team": [
        ("Ryan Kabbes", "ryankabbes@gmail.com"),
        ("Kevin Driggs", "kevdriggs25@gmail.com"),
        # 2026-09-08 (Eve), regla de dos semanas: Gary Whitaker II sale de la
        # capitanía de Carlos (B2B - All Units, cero en WE 09.06 y WE 08.30).
        # Este grupo es COMPARTIDO (distro.GROUPS + screenshot_email
        # .DISTRO_GROUPS), así que la baja también lo saca del correo del Org
        # Sales Board y del Override Bulletin — igual que con Ethan McKendree.
        # Su dirección sale además de config.RECIPIENTS["carlos"], porque
        # seed_groups.py RECONSTRUYE este grupo desde esa lista.
        ("Gary Whitaker II", "wgary.att@gmail.com"),
    ],
    # 2026-09-08 (Eve), regla de dos semanas: Roberto Luconi sale de la capitanía
    # de Pat (las DOS cajas fiber, cero en WE 09.06 y WE 08.30). Su dirección
    # sale también de config.RECIPIENTS["pat"] — seed_groups reconstruye el grupo
    # desde ahí. Su tarjeta queda en "ATT Fiber Owners", que NO se toca: es el
    # padrón de dueños ATT Fiber, no esta capitanía (mismo criterio que con Steve
    # McElwee el 2026-08-20).
    "Pat's Captainship": [
        ("Roberto Luconi", "rluconi17@gmail.com"),
        # 2026-11-30 (Tony/Eve): Alex Touati vuelve a la capitania de Tony.
        ("Alex Touati", "skandertouati77@gmail.com"),
        # 2026-12-16 (Eve), regla de dos semanas: Francisco Castillo (las dos
        # cajas fiber, cero en WE 12.13 y WE 12.06). Sale de RECIPIENTS["pat"].
        ("Francisco Castillo", "f.castillo0021@gmail.com"),
        # 2026-12-29 (Eve), regla de dos semanas: Nigel Gilbert (las dos cajas
        # fiber, cero en WE 12.27 y WE 12.20). Sale de RECIPIENTS["pat"].
        ("Nigel Gilbert", "npgilbert00@gmail.com"),
    ],
    "Khalil's Captainship": [
        ("Ayleen Gonzalez", "agonzalezz25@outlook.com"),
    ],
    # 2026-08-24 (Eve): Jesus Hawthorne sale de TODAS las listas de distribución.
    # Su tarjeta está en UN solo grupo vivo ("ATT Fiber Owners") y en ninguna lista
    # de código (grep de nombre y de mail: 0 hits en distro_fallback.json,
    # captainship_drafts.config.RECIPIENTS, scheduled_6_days_out.email_send y
    # leaders_call). Para que el reset semanal no lo reponga va además en
    # fiber_owners_distro/excludes.json. Ojo: ese grupo existe en DOS cuentas
    # (raffi127 + alphaletereporting, ALL_TARGETS de fiber_owners_distro.run) y este
    # módulo sólo escribe en alphaletereporting.
    "ATT Fiber Owners": [
        # 2026-12-18 (Eve): JC Pascual, oficina 22976 cerrada, sin mails.
        ("JC Pascual", "jpascual@elevaremanagementinc.com"),
        ("Jesus Hawthorne", "jesus_hawthorne@yahoo.com"),
        # 2026-09-14 (Eve): Eric Martinez, shut down — va tambien en
        # fiber_owners_distro/excludes.json para que el reset semanal no lo reponga.
        ("Eric Martinez", "ericdmartinez222@gmail.com"),
        # 2026-09-14 (Eve): Kimberly Rodriguez, idem (tarjeta "Kim Rodriguez").
        ("Kimberly Rodriguez", "kimberlyatt458@gmail.com"),
        # 2026-10-23 (Eve): Ja Mosley, oficina cerrada — ver "Chan's Captainship".
        ("Ja Mosley", "jamosleybiz@gmail.com"),
        # 2026-10-29 (Raf): Brian Tran, oficina cerrada — ver "Sahil's Captainship".
        ("Brian Tran", "ttran.brian@gmail.com"),
        # 2026-12-09 (Eve): Andre Burton, oficina cerrada — ver "Sahil's Captainship".
        ("Andre Burton", "andre082702@gmail.com"),
    ],
    # 2026-10-29 (Raf): Brian Tran, oficina 23082 (Sky Nova) cerrada — "He shut
    # down! Marcellus moved to Cleveland and is taking over." Su mail tambien
    # salio de captainship_drafts.config.RECIPIENTS["sahil"].
    "Sahil's Captainship": [
        ("Brian Tran", "ttran.brian@gmail.com"),
        # 2026-12-09 (Eve): Andre Burton, oficina 22041 (Kaizen Solutions) cerrada — Eve 2026-12-09: "andre burton cerro, apagalo for good".
        ("Andre Burton", "andre082702@gmail.com"),
    ],
    # 2026-08-24 (Eve): Lizette Ruiz comes off Eveliz's captainship only — same
    # shape as Milan Godbolt below. Her address also left
    # captainship_drafts.config.RECIPIENTS["eveliz"] and Tableau is pinned in
    # shared/captainship_pins under "Eveliz". This group is NOT shared with the
    # org board mail, and her card stays on "Alphalete Org Owners": she is
    # still a B2B ICD of the org, just not one of Eveliz's.
    "Eveliz's Captainship": [
        ("Lizette Ruiz", "lizetteruiz0510@gmail.com"),
    ],
    "Colten's Captainship": [
        ("Javeon Lara", "javeonterrell@gmail.com"),
        ("Selena Powers", "selena.powersmiami@gmail.com"),   # listed twice on the card
        # 2026-08-21 (Eve): Milan Godbolt comes off Colten's captainship — a
        # different reason from the two-week zero rule above, same removal. His
        # three board rows went the same day and Tableau is pinned in
        # shared/captainship_pins under "Colten". This group is NOT shared with
        # the org board mail, so nothing else changes for him.
        ("Milan Godbolt", "arisesolutions.milan@gmail.com"),
        # 2026-08-27 (Eve): Marcos Barbosa, same shape as Milan a week earlier
        # — off Colten's captainship AND out from under Colten's org in the
        # bulletins (his 'Lucy Org Tree' podium row and his 'Org Tree' node).
        # Three board rows and four rows on 'Churn - Colten Wright (NDS)' went
        # the same day; Tableau is pinned in shared/captainship_pins under
        # "Colten". His card is on NO other live group, so this is the last
        # report he was getting.
        ("Marcos Barbosa", "marcosbarbosa.entrepeneur@gmail.com"),
        # 2026-08-31 (Eve): Fernando Munoz, tercero de la misma forma. Fuera de
        # la capitania de Colten: sus filas del board y de
        # 'Churn - Colten Wright (NDS)' se fueron el mismo dia, su direccion
        # salio de captainship_drafts.config.RECIPIENTS["colten"] y Tableau
        # queda pinneado en shared/captainship_pins bajo "Colten". Este grupo
        # NO es compartido con el mail del Org Sales Board; sigue siendo ICD
        # NDS del org (oficina 22604) en todo lo demas.
        ("Fernando Munoz", "fernandomunoz710@icloud.com"),
        # 2026-10-07 (Colten, por mail): Kyle Campas sale del reporte de la
        # capitania de Colten. Fuera tambien de config.RECIPIENTS["colten"] y
        # pinneado en shared/captainship_pins bajo "Colten". Grupo NO compartido
        # con el mail del Org Sales Board.
        ("Kyle Campas", "campas.kyle@gmail.com"),
        # 2026-12-22 (Eve), regla de dos semanas: Lj Brown (ATT NDS - All
        # Units, cero en WE 12.20 y WE 12.13). Sale de RECIPIENTS["colten"].
        ("Lj Brown", "lajaviusbrown@yahoo.com"),
    ],
    # 2026-09-15 (Eve), regla de dos semanas: Max Powell sale de la capitania de
    # Luis (B2B - All Units, cero en WE 09.13 y WE 09.06). Su direccion sale
    # tambien de config.RECIPIENTS["luis"] — seed_groups reconstruye el grupo
    # desde ahi. Este grupo NO es compartido con el mail del Org Sales Board.
    # 2026-12-09 (Eve): Kyle Campas cerro su oficina — sale de la capitania de
    # Dana. Fuera tambien de config.RECIPIENTS["dana"] y pinneado en
    # shared/captainship_pins bajo "Dana".
    "Dana's Captainship": [
        ("Kyle Campas", "campas.kyle@gmail.com"),
    ],
    "Luis' Captainship": [
        ("Max Powell", "maxpowell145@gmail.com"),
        # 2026-11-03 (Eve), regla de dos semanas: Roberto Rodriguez (B2B - All
        # Units, cero en WE 11.01 y WE 10.25). Mismo caso que Max.
        ("Roberto Rodriguez", "rob.diamondbiz@gmail.com"),
    ],
}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


def _members(svc, group: dict) -> list:
    """[{resourceName, name, emails:[lower]}] for a group — same shape from
    either token, so plan and apply compare like for like."""
    full = svc.contactGroups().get(
        resourceName=group["resourceName"], maxMembers=1000).execute()
    rns = full.get("memberResourceNames", []) or []
    out = []
    for i in range(0, len(rns), 200):
        resp = svc.people().getBatchGet(
            resourceNames=rns[i:i + 200],
            personFields="names,emailAddresses").execute()
        for r in resp.get("responses", []):
            p = r.get("person", {})
            out.append({
                "resourceName": p.get("resourceName"),
                "name": (p.get("names") or [{}])[0].get("displayName", ""),
                "emails": [_norm(e.get("value")) for e in (p.get("emailAddresses") or [])
                           if e.get("value")],
            })
    return out


def _find_group(svc, name: str):
    tok = None
    while True:
        r = svc.contactGroups().list(pageSize=200, pageToken=tok).execute()
        for g in r.get("contactGroups", []):
            if _norm(g["name"]) == _norm(name):
                return g
        tok = r.get("nextPageToken")
        if not tok:
            return None


def _service(apply: bool, account: str = ACCOUNT):
    """Read-only service for the plan; read-write for the apply.

    `account` exists because ONE group name can live in two mailboxes: the
    reporting account and raffi127's personal contacts BOTH hold an "ATT Fiber
    Owners" group, and fiber_owners_distro.run syncs the two (its ALL_TARGETS).
    A removal run only here leaves the person on Raf's copy. The read-only plan
    always reads the reporting account (the one token every machine has), so
    --account only changes where --apply writes. (Eve 2026-08-24.)
    """
    from googleapiclient.discovery import build
    if apply:
        from automations.fiber_owners_distro import contacts_write as cw
        if not cw.token_path(account).exists():
            raise SystemExit(
                f"No hay token de ESCRITURA en {cw.token_path(account)}.\n"
                f"Corré una vez, con navegador:\n"
                f"  python -m automations.fiber_owners_distro.contacts_write "
                f"--authorize --account {account}")
        creds = cw.load_credentials(account)
    else:
        from automations.shared import contacts_auth as ca
        creds = ca.load_credentials()
    return build("people", "v1", credentials=creds, cache_discovery=False)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="org_sales_board.distro_remove")
    ap.add_argument("--apply", action="store_true", help="write (default: plan only)")
    ap.add_argument("--only", default=None, help="one group name, for a partial run")
    ap.add_argument("--account", default=ACCOUNT,
                    help="qué buzón de Contacts escribe --apply (default: la cuenta de reportes). 'ATT Fiber Owners' vive TAMBIÉN en raffi127@gmail.com, cuyo token rw está en la mini.")
    args = ap.parse_args(argv)

    svc = _service(args.apply, args.account)
    todo = {k: v for k, v in REMOVALS.items()
            if not args.only or _norm(k) == _norm(args.only)}
    total = missing = 0
    print(f"=== distro_remove ({'APPLY' if args.apply else 'plan'}) "
          f"— {args.account if args.apply else ACCOUNT}")
    for gname, targets in todo.items():
        g = _find_group(svc, gname)
        if not g:
            print(f"\n### {gname}: GRUPO NO ENCONTRADO — nada que hacer")
            continue
        members = _members(svc, g)
        hit = []
        for who, addr in targets:
            m = next((m for m in members
                      if _norm(addr) in m["emails"] or _norm(who) == _norm(m["name"])), None)
            if m:
                hit.append(m)
                print(f"  {gname:<24} - {who:<18} {addr:<32} "
                      f"(card: {m['name'] or '—'}, {len(m['emails'])} dir.)")
            else:
                missing += 1
                print(f"  {gname:<24} · {who:<18} {addr:<32} ya no estaba")
        total += len(hit)
        if hit and args.apply:
            from automations.fiber_owners_distro import contacts_write as cw
            cw.remove_members(svc, g, hit)
            left = {m["resourceName"] for m in _members(svc, g)}
            still = [m["name"] or m["emails"][0] for m in hit if m["resourceName"] in left]
            print(f"  {gname}: {len(hit)} baja(s)"
                  + (f" — ⚠ SIGUEN: {', '.join(still)}" if still else " ✓"))
    print(f"\n{total} baja(s){' aplicadas' if args.apply else ' a aplicar'}"
          f"{f', {missing} ya no estaban' if missing else ''}")
    if not args.apply:
        print("plan — nada escrito.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
