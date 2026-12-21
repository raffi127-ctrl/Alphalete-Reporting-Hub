"""Who each office's night mail goes to: its OWNER, and Eve.

Raf 2026-09-15: "For 9:00 pm local time knocks. Can we make it where it only
gets emailed to the specific individual of the knocks?" — Eve, same day: "por
ahora dejemoslo en el owner de la oficina y eve". Until then the night went to
the whole captainship distro as one thread, so every owner saw every other
office's close.

WHY A PINNED TABLE and not a lookup in Contacts at send time. The captainship
distros are lists of ADDRESSES; nothing there says which address is which
office's owner, and matching a board name against a contact name by hand at 9
PM is how one owner's numbers land in another owner's inbox. So the pairs were
read ONCE (2026-09-15, People API, read-only, alphaletereporting@gmail.com) off
the members of the eight night-knocks captainship groups, and pinned here.
Where a person has two addresses in Contacts (Chris Williams, Sam Park, Sahil
Multani) the one in HIS CAPTAINSHIP GROUP wins — it is the one that already
receives his reports.

KEYED BY THE ORG SALES BOARD'S SPELLING, the same names zones.ICD_TIMEZONES
uses, because that is what the roster hands the tick. An office with no line
here is NOT mailed to anybody: it is recorded as an office failure and Eve is
told right away (run.alert_now). An owner email change goes here AND in
Contacts (see captainship_drafts/config.RECIPIENTS for the same rule).
"""
from __future__ import annotations

from typing import Dict, List, Optional

# No copy to Eve any more (Eve 2026-11-19): an owner with a problem replies
# to the mail, and the reply lands in alphaletereporting@gmail.com (the From).
# Failure alerts still go to Eve (mail.ALERT_RECIPIENTS).

OWNER_EMAILS: Dict[str, str] = {
    # rafael
    "Rafael Hidalgo":      "raffi127@gmail.com",
    "Aya Al-Khafaji":      "Ayakhafaji02@gmail.com",
    "Cody Cannon":         "codycannon1993@gmail.com",
    "Cyrus Wade":          "cywadeambient@gmail.com",
    "Haytham Nagi":        "haythamnagi1@gmail.com",
    "Hasan Salame":        "hsalame1124@gmail.com",       # IN 2026-11-24 (Raf)
    "Jacob Dover":         "doverjacob94@gmail.com",
    "Joseph Logan":        "Loganjoseph81@yahoo.com",
    "Kash Rai":            "Palace.kash@gmail.com",
    "Muhammad Haque":      "m.hammad.malikk@gmail.com",   # Contacts: "Hammad Malik"
    "Nii Tagoe":           "niitagoe4@gmail.com",         # Contacts: "Nii Teiko - Tagoe"
    "Nuri Burgos":         "nuri@22select.com",
    "Omar Mohamad":        "oomohamad98@gmail.com",      # IN 2026-10-27 (Eve)
    "Rashad Reed":         "rashadreed715@gmail.com",
    "Salik Mallick":       "salikmallick6@gmail.com",
    "Trang Canavan":       "trang.lecanavan@gmail.com",
    # rafael + chan (EXTRA_KNOCK_OWNERS, 2026-09-24): office 23858, run by
    # Shealey for Angel Padilla — Angel gets a copy (EXTRA_RECIPIENTS below).
    "Shealey Miller":      "miller10xbusiness@gmail.com",
    # chan
    "Carissa Ng":          "carissang46@gmail.com",
    "Chan Park":           "parkwchan19@gmail.com",
    "Coel Reif":           "coel.g.reif@gmail.com",
    # Ja Mosley (jamosleybiz@gmail.com) OUT 2026-10-23: office 23882 closed (Eve).
    "Marcial Rodriguez":   "marcial.enrique@yahoo.com",
    "Nicholas Weldon":     "nweldon0130@gmail.com",
    # IN 2026-12-01 (Chan Park, mail a su capitania): knocks only, office
    # 24313 (EXTRA_KNOCK_OWNERS). Same address as captainship_drafts RECIPIENTS.
    "Jaden Prevost":       "jaden.m.prevost@gmail.com",
    # starr
    "Blue Mendoza":        "adreyb15@gmail.com",
    # JC Pascual OUT 2026-12-18: office 22976 closed (Eve).
    # Juan Botero Berrio (juanbotero0120@gmail.com) OUT 2026-11-05: off Starr's
    # captainship (Starr). Miguel Zaragoza IN the same day.
    "Miguel Zaragoza":     "nobilismarketinggroup@gmail.com",
    "Milly Villagrana":    "milly.vinceremarketing@gmail.com",
    "Natalia Gwarda":      "nataliagwarda@gmail.com",
    "Oren Shezaf":         "omniamanagementinc@gmail.com",
    "Starr Rodenhurst":    "starr.novamanagement@gmail.com",
    # tony
    "Chris Williams":      "kingslegacyconsultants@gmail.com",
    "German Lopez":        "orbitc2025@gmail.com",
    # Jay Turnage (clearviewc.inc@gmail.com) OUT 2026-11-30: off Tony's
    # captainship, doing Spectrum (Tony).
    "Kobe Cireus":         "kcireus@gmail.com",
    "Tony Chavez":         "tonycv1920@gmail.com",
    # raf — IN 2026-12-16 (Eve OK). Vincent: captainship_drafts/config.py;
    # Ryan: resources/owner-slack-ids.md.
    "Vincent Dodson":      "vincentroisdodsonjr@gmail.com",
    "Ryan Mcspadden":      "rmcspadden95@gmail.com",
    # sahil
    # Andre Burton (andre082702@gmail.com) OUT 2026-12-09: office 22041 closed
    # (Eve). Also on run.CLOSED_OFFICES so the board roster can't bring him back.
    # Brian Tran (ttran.brian@gmail.com) OUT 2026-10-29: office 23082 closed (Raf).
    "Marcellus Butler":    "marcellusbutlerjr@gmail.com",
    "Sahil Multani":       "multani.business@gmail.com",
    "Sam Park":            "samjpark1497@gmail.com",      # IN 2026-12-10, from Chan
    # jess
    "Jennifer Figueroa":   "jenniferfigueroa55@gmail.com",
    "Mercy Ohiokhai":      "mercel.management@gmail.com",
    "Sebastian Gutierrez": "sebbogutierrez@gmail.com",
    # IN 2026-12-16 (Eve OK): placed by that day's harvest. Same addresses
    # as captainship_drafts/config.py.
    "Jess Lieberman":      "jlieberman5m@gmail.com",
    "Ozzy Centeno":        "osvaldocenteno101@gmail.com",
    "Sheree Rodriguez":    "sheree0795@gmail.com",
    # pat
    "Eric Zech":           "ericzech23@gmail.com",
    "Francisco Castillo":  "f.castillo0021@gmail.com",
    "Gabe Perez":          "gperez3rd@yahoo.com",
    "Hasani Lynch":        "hasanilynch17@gmail.com",
    "John Richard Young":  "youngjohnrichard@gmail.com",
    "Stergios Kasapidis":  "kasapidisstergios@gmail.com",
    "Tre Mitchell":        "tre.mitchell60@gmail.com",
    # wayne
    "Christian Esposito":  "resoundinc@gmail.com",
    "Michael Murphy":      "alistacquisition@gmail.com",
    # BACK IN 2026-12-21 (Wayne: "add Eli out of Little Rock").
    "Elijah Armstrong":    "armstronge719@gmail.com",
    # IN 2026-12-21 (Eve OK). Zone pending harvest_zones --only wayne.
    "Aiye Afariogun":      "aiye.afariogun.b@gmail.com",
    # NDS (Eve 2026-09-15 evening: the 9 PM mail goes to the NDS captainships
    # too). Read the same way as the rest: People API, read-only, members of
    # "Khalil's / Colten's / Jairo's Captainship". Every roster owner is here,
    # not only the ones with Office Access today — an owner whose access is
    # granted later then needs only a zone line in zones.py.
    # khalil
    "Khalil Mansour":      "Khalilmmansour@gmail.com",
    "Isaiah Revelle":      "isaiah.revelle@gmail.com",
    "Maxamad Aden":        "maxamed.hersi6292@gmail.com",  # Contacts: "Max Aden"
    "Juan Lucio":          "n.lucio326@gmail.com",
    "Zaid Arabiyat":       "zaid.m.arabiyat@gmail.com",
    # IN 2026-12-16 (Eve OK), addresses from captainship_drafts/config.py.
    "Atef Choudhury":      "atefchoudhury349@gmail.com",
    "Carlos Hidalgo":      "CarlosHidalgo349@gmail.com",
    # colten
    "Colten Wright":       "coltenwrightsc@gmail.com",
    "Jose Velasquez":      "josevelasquezlsm@gmail.com",
    "Taylor Nickerson":    "legacy.mgmtteam@gmail.com",
    "Joseph Delgado":      "josephdelgadosc@gmail.com",
    "Logan Waite":         "logan.waite24@gmail.com",
    "George Delgado":      "georgedelgadod2d@gmail.com",
    "Karrington Moody":    "coastalcreativeconcepts@yahoo.com",
    "Lj Brown":            "lajaviusbrown@yahoo.com",     # Contacts: "Lajavius Brown"
    # Kyle Campas OUT 2026-12-09: cerro su oficina.
    "Noah Dubale":         "dubalenoah@gmail.com",
    # IN 2026-11-25 (Nicholas Weldon, mail "EOD summary for OOF"): Justin runs
    # OOF in Louisville, KY. Address = his Slack profile (Alphalete workspace).
    "Justin Clowdus":      "highimpactsolutionsjc@gmail.com",
    # jairo
    "Jairo Ruiz":          "jairoruizpmg@gmail.com",
    "Drew Tepper":         "drewtepp2735@gmail.com",
    "Fernando Munoz":      "fernandomunoz710@icloud.com",
    # Two "Frank Matos" contacts in the group; the company address is the one
    # listed twice there. No Office Access yet, so it mails nobody today.
    "Frank Matos":         "fm.peakmanagementinc@gmail.com",
    "Justin Fermin":       "ferminjustin71@gmail.com",
    # OUT 2026-11-25 (Jairo, por mail): Isaac Amissah sale de la capitania.
    "Abdallah Ghousheh":   "Ghoushehbusiness@gmail.com",
    # no captainship (run.SOLO_OFFICES). Rafael 2026-10-24, mail "Aaron Nimako
    # - knocking report" — Aaron answered on that thread from this address.
    "Aaron Nimako":        "aaron.nimako@gmail.com",
    # Rafael 2026-11-04, mail "Knocking report": both answered on that thread.
    "Alex Roberts":        "robertsalexc14@gmail.com",
    "Austin Eldredge":     "aeldredge90@gmail.com",
}


# More people on ONE office's mail besides its owner. Rafael 2026-09-23: "you
# can include angel in the email as well for the daily knocks" — Shealey runs
# his 23858 office, so he gets her board too.
EXTRA_RECIPIENTS: Dict[str, List[str]] = {
    "Shealey Miller": ["padilla10x2001@gmail.com"],   # Angel Padilla
    # Starr 2026-10-07 (Raf forwarded, "Can we get this for Gabe please?"):
    # "can I get sent this sheet for Gabe's office please every night" —
    # office 22189, on Pat's captainship, so Starr's own mail never had it.
    "Gabe Perez": ["starr.novamanagement@gmail.com"],  # Starr Rodenhurst
    # Rafael 2026-11-03 (mail "Knocking data of chat"): "can we give Blake the
    # nightly knocking report of Chan Park?" Blake Welle, B2B captain, office
    # 15623. Only Chan's own office mail, not the rest of Chan's captainship.
    "Chan Park": ["blakew.mobility@gmail.com"],        # Blake Welle
    # Taylor Nickerson 2026-11-24 (mail "Add someone to mail list", Raf sent
    # her to Eve): add her assistant manager to the daily knocks mail.
    "Taylor Nickerson": ["kxmarii@gmail.com"],         # Taylor's asst. manager
    # Nicholas Weldon 2026-11-25 (mail "EOD summary for OOF"): "add both Colten
    # and myself to the daily email" — Nicholas is Justin's promoting owner,
    # Colten his captain.
    "Justin Clowdus": ["coltenwrightsc@gmail.com",     # Colten Wright
                       "nweldon0130@gmail.com"],       # Nicholas Weldon
}


def _key(name: str) -> str:
    return " ".join((name or "").lower().split())


_BY_KEY = {_key(k): v for k, v in OWNER_EMAILS.items()}
_EXTRA_BY_KEY = {_key(k): v for k, v in EXTRA_RECIPIENTS.items()}


def owner_email(*names: str) -> Optional[str]:
    """The owner's address for the first of `names` that is on file — pass the
    board spelling first, then the alias-canonical one."""
    for n in names:
        hit = _BY_KEY.get(_key(n))
        if hit:
            return hit
    return None


def recipients(*names: str) -> List[str]:
    """[owner, any EXTRA_RECIPIENTS] for one office, or [] when the
    owner has no address."""
    owner = owner_email(*names)
    if not owner:
        return []
    out = [owner]
    for n in names:
        for a in _EXTRA_BY_KEY.get(_key(n), ()):
            if a.lower() not in {x.lower() for x in out}:
                out.append(a)
    return out
