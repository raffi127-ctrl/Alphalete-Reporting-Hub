"""Spectrum (Charter) reps for our copy of the Sales Board (Eve 2026-12-07).

WHY. OwnerVille only has AT&T activity: TeleMapper knocks and the AT&T order log. A Spectrum rep is
set up in OwnerVille (campaign "Charter Communications D2D - SCI") but knocks in OpenDoor and sells
through Charter, so the OwnerVille board shows them nowhere. Our sheet has them (Campaign column,
SPECTRUM TOTALS row). The board we hand to OwnerVille as the model has to have them too.

SOURCES, spelled out:
  knocks  VAs' Data (1qUiljtW...) -> tab 'Spectrum Knocks' -> Date | Rep ("Last, First") | Doors |
          Total Talk-To's. Lucy 4 fills it from OpenDoor every 15 minutes (spectrum_knocks.fill).
  sales   Charter's Tableau 'Charter D2D Sales Metrics' -> Order Log Raw, one row per line. The
          morning Spectrum Order Log run (spectrum_order_log.run) copies the lines it read into the
          bridge sheet's 'spectrum_sales' tab (save_order_lines), and ov_pull reads them from there:
          the Lucy that pulls OwnerVille does not log into Charter's Tableau.
  people  OwnerVille's Sales Reps list (p=20 getRepList, terminated_reps.ov_retire.roster): the rep's
          OwnerVille id, start date and termination date. A name OwnerVille does not know still shows,
          under its own name, and is listed in `unmatched`.

COUNTS. Internet -> INT, Video/TV -> DTV, Mobile -> NL, on the sale date (the sheet counts a sale the
day it is sold). A canceled line still counts on its sale date and adds one Cx on its cancel date
(the sale date when Charter has no cancel date), the way the AT&T columns work.

OUTPUT. data.json gets a `spectrum` block the CURRENT board page ignores; only a page that knows it
(artifact_spectrum/) shows Spectrum, so nothing changes on the live board until it is approved.
"""
from __future__ import annotations  # Lucy runs Python 3.9

import datetime as dt
import json
import re
import unicodedata
from typing import Dict, Iterable, List, Optional

KNOCKS_SHEET_ID = "1qUiljtWXhcy3OGhQ_81LnNPIsUXjad3MJi-VzjEIDV8"   # VAs' Data
KNOCKS_TAB = "Spectrum Knocks"
SALES_TAB = "spectrum_sales"                                        # in the bridge sheet
SALES_HEADER = ["Rep", "Sale Date", "Product Type", "Package", "Status", "Cancel Date", "Order #"]
CLIENT = "Spectrum"


# ------------------------------------------------------------------ names and dates
def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z ]", " ", s.replace("-", " ").replace("'", "")).split())


def first_last(name: str) -> str:
    """'Dale, Aric' -> 'Aric Dale'; 'Aric Dale' stays."""
    name = str(name or "").strip()
    if "," in name:
        last, first = name.split(",", 1)
        name = first.strip() + " " + last.strip()
    return " ".join(name.split())


def to_iso(v) -> str:
    """'11/17/2026', '11-30-2026', '2026-11-30', or a sheet serial like 46362 -> '2026-11-30'; else ''."""
    if v is None or v == "":
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return (dt.date(1899, 12, 30) + dt.timedelta(days=int(v))).isoformat()
    txt = str(v).strip()
    for fmt in ("%m/%d/%Y", "%m-%d-%Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(txt[:10], fmt).date().isoformat()
        except ValueError:
            pass
    try:
        return (dt.date(1899, 12, 30) + dt.timedelta(days=int(float(txt)))).isoformat()
    except ValueError:
        return ""


def _num(v) -> int:
    try:
        return int(float(str(v).replace(",", "").strip() or 0))
    except ValueError:
        return 0


# ------------------------------------------------------------------ matching to OwnerVille
class Roster:
    """OwnerVille people by name. `reps` = ov_retire.roster() rows: pk, name, email, start, retired,
    roster ('active' | 'lead' | 'admin' | 'inactive')."""

    def __init__(self, reps: Iterable[dict]):
        self.reps = [r for r in reps if r.get("pk")]
        self.by = {}
        for r in self.reps:
            self.by.setdefault(norm(r["name"]), []).append(r)

    @staticmethod
    def _best(cands: List[dict]) -> Optional[dict]:
        if not cands:
            return None
        live = [r for r in cands if r.get("roster") != "inactive"]
        pool = list({r["pk"]: r for r in (live or cands)}.values())   # one person on two lists = one
        return pool[0] if len(pool) == 1 else None      # two live people with one name: don't guess

    def find(self, name: str) -> Optional[dict]:
        want = norm(first_last(name))
        hit = self._best(self.by.get(want, []))
        if hit:
            return hit
        # OpenDoor sometimes has the two names the other way round ("Milagros, Colon" = Milagros Colon).
        w = want.split()
        if len(w) == 2:
            hit = self._best(self.by.get(w[1] + " " + w[0], []))
            if hit:
                return hit
        # Middle names / second surnames: same first name, one name's words inside the other's
        # ("Zyon Wells" = "Zyon Wells McMillan"; "Nick Whitehead" is not caught -- nicknames stay unmatched).
        w = want.split()
        if not w:
            return None
        cands = []
        for r in self.reps:
            h = norm(r["name"]).split()
            if h and h[0] == w[0] and (set(w) <= set(h) or set(h) <= set(w)):
                cands.append(r)
        return self._best(cands)


# ------------------------------------------------------------------ sales lines
def kind_of(product_type: str, package: str = "") -> str:
    """'int' | 'dtv' | 'nl' | '' for one Charter order line."""
    t = norm(product_type) + " " + norm(package)
    if "mobile" in t or "line" in t.split():
        return "nl"
    if "video" in t or " tv" in " " + t or "television" in t:
        return "dtv"
    if "internet" in t or "broadband" in t or "data" in t.split():
        return "int"
    return ""


def is_canceled(status: str) -> bool:
    return norm(status).startswith("cancel")


def save_order_lines(recs: List[dict], client=None) -> int:
    """Copy the Order Log lines (spectrum_order_log.run's records) into the bridge sheet's
    'spectrum_sales' tab, replacing what was there. Returns the number of lines written."""
    from automations.ov_sales_board.sheet_import import BRIDGE_SHEET_ID
    if client is None:
        from automations.recruiting_report.fill import _client
        client = _client()
    sh = client.open_by_key(BRIDGE_SHEET_ID)
    try:
        ws = sh.worksheet(SALES_TAB)
    except Exception:  # noqa: BLE001 -- not found: first run
        ws = sh.add_worksheet(title=SALES_TAB, rows=max(len(recs) + 10, 100), cols=len(SALES_HEADER))
    rows = [SALES_HEADER] + [[str(r.get(h, "") or "") for h in SALES_HEADER] for r in recs]
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    rows[0] = SALES_HEADER + ["saved " + stamp]
    ws.clear()
    ws.update(values=rows, range_name="A1", value_input_option="RAW")
    return len(recs)


def load_order_lines(client) -> "tuple[List[dict], str]":
    """(lines, 'saved <when>') from the bridge sheet's 'spectrum_sales' tab; ([], '') when missing."""
    from automations.ov_sales_board.sheet_import import BRIDGE_SHEET_ID
    try:
        values = client.open_by_key(BRIDGE_SHEET_ID).worksheet(SALES_TAB).get_all_values()
    except Exception:  # noqa: BLE001
        return [], ""
    if not values:
        return [], ""
    head = values[0]
    saved = next((h for h in head if h.startswith("saved ")), "")
    lines = [dict(zip(head, r)) for r in values[1:] if any(c.strip() for c in r)]
    return lines, saved


def load_knock_rows(client) -> List[dict]:
    """[{rep, date (iso), doors, tt}] from VAs' Data > 'Spectrum Knocks'. Columns by header label."""
    ws = client.open_by_key(KNOCKS_SHEET_ID).worksheet(KNOCKS_TAB)
    raw = ws.get_all_values(value_render_option="UNFORMATTED_VALUE")
    if not raw:
        return []
    head = [norm(h) for h in raw[0]]

    def col(label):
        lab = norm(label)
        return head.index(lab) if lab in head else None
    di, ri, ki, ti = col("Date"), col("Rep"), col("Doors"), col("Total Talk-To's")
    if None in (di, ri, ki):
        raise RuntimeError("'%s' lost its Date / Rep / Doors header: %s" % (KNOCKS_TAB, raw[0]))
    out = []
    for r in raw[1:]:
        r = list(r) + [""] * (len(raw[0]) - len(r))
        iso, rep = to_iso(r[di]), str(r[ri]).strip()
        if iso and rep:
            out.append({"rep": rep, "date": iso, "doors": _num(r[ki]),
                        "tt": _num(r[ti]) if ti is not None else 0})
    return out


# ------------------------------------------------------------------ the block
def build(roster: Roster, knock_rows: List[dict], order_lines: List[dict], *,
          knock_from: str, sales_from: str, sales_saved: str = "") -> Dict:
    """The data.json `spectrum` block:
        knocks  [[pk, iso, doors, talk-tos]]
        sales   [[pk, iso, int, dtv, nl, cx]]
        people  {pk: {name, start, term, email}}     (everyone above)
        unmatched {knocks: [names], sales: [names]}   (shown under their own name, pk 'sp:<name>')
    pk = the OwnerVille id when OwnerVille knows the name, else 'sp:' + the name."""
    people: Dict[str, dict] = {}
    unmatched = {"knocks": set(), "sales": set()}

    def pk_of(name: str, src: str) -> str:
        shown = first_last(name)
        hit = roster.find(shown)
        if hit:
            pk = str(hit["pk"])
            people.setdefault(pk, {"name": hit["name"], "start": to_iso(hit.get("start")),
                                   "term": to_iso(hit.get("retired")), "email": hit.get("email", "")})
            return pk
        unmatched[src].add(shown)
        pk = "sp:" + norm(shown)
        people.setdefault(pk, {"name": shown.title() if shown.isupper() else shown,
                               "start": "", "term": "", "email": ""})
        return pk

    knocks: Dict[tuple, list] = {}
    for k in knock_rows:
        if k["date"] < knock_from:
            continue
        key = (pk_of(k["rep"], "knocks"), k["date"])
        cell = knocks.setdefault(key, [0, 0])
        cell[0] += k["doors"]
        cell[1] += k["tt"]

    sales: Dict[tuple, list] = {}
    skipped = 0
    for line in order_lines:
        rep, sold = line.get("Rep", ""), to_iso(line.get("Sale Date"))
        if not rep.strip() or not sold:
            continue
        pk = pk_of(rep, "sales")
        kind = kind_of(line.get("Product Type", ""), line.get("Package", ""))
        if sold >= sales_from:
            if kind:
                c = sales.setdefault((pk, sold), [0, 0, 0, 0])
                c[["int", "dtv", "nl"].index(kind)] += 1
            else:
                skipped += 1
        if is_canceled(line.get("Status", "")):
            gone = to_iso(line.get("Cancel Date")) or sold
            if gone >= sales_from:
                sales.setdefault((pk, gone), [0, 0, 0, 0])[3] += 1

    return {
        "client": CLIENT,
        "knocks": [[pk, iso] + v for (pk, iso), v in sorted(knocks.items(), key=lambda x: (x[0][1], x[0][0]))],
        "sales": [[pk, iso] + v for (pk, iso), v in sorted(sales.items(), key=lambda x: (x[0][1], x[0][0]))],
        "people": people,
        "unmatched": {k: sorted(v) for k, v in unmatched.items()},
        "salesSaved": sales_saved,
        "skippedLines": skipped,
    }


def sheet_starts(client) -> Dict[str, str]:
    """{norm(name): iso start} from our Alphalete SALES BOARD sheet's Start Date column (this week's tab,
    else last week's). Fills the start date of a Spectrum rep OwnerVille's list did not give us, so the
    board still shows their week (Amarea Johnson, Khalil Lofton, Eve 12/07). Never fails: {}."""
    import datetime as dt
    try:
        from automations.alphalete_sales_board import config as C, fill as F
        from automations.rep_sales_fill import board as B
        book = client.open_by_key(C.SPREADSHEET_ID)
        titles = [w.title for w in book.worksheets()]
        today = dt.date.today()
        sun = today + dt.timedelta(days=6 - today.weekday())
        for s in (sun, sun - dt.timedelta(days=7)):
            t = F.TN.find(titles, F.tab_title(s))
            if not t:
                continue
            g = book.worksheet(t).get_all_values()
            col = next((c for c in range(1, len(g[0]) + 1)
                        if " ".join(B.cell(g, 1, c).split()).lower().startswith("start date")), None)
            if not col:
                return {}
            out = {}
            for r in range(4, B.last_rep_row(g) + 1):
                n, v = re.sub(r"\s*\(.*?\)", "", B.cell(g, r, 3)).strip(), to_iso(B.cell(g, r, col).strip())
                if n and v:
                    out[norm(n)] = v
            return out
    except Exception as e:  # noqa: BLE001
        print("sheet start dates skipped (%s)" % type(e).__name__)
    return {}


def block_for(data: dict, roster_rows: List[dict], client=None) -> Dict:
    """Everything ov_pull needs: read both sources and build the block for this data.json."""
    if client is None:
        from automations.recruiting_report.fill import _client
        client = _client()
    knock_rows = load_knock_rows(client)
    lines, saved = load_order_lines(client)
    # Reps OwnerVille already retired are not on its live list, but this data.json still has them
    # (with their id) when they knocked or sold for AT&T: Wilcher, Brogdon, Lemsy Vazquez (12/07).
    seen = {str(r.get("pk")) for r in roster_rows}
    extra = [{"pk": str(pk), "name": p.get("name", ""), "email": p.get("email", ""), "start": p.get("start", ""),
              "retired": p.get("term", ""), "roster": "inactive" if p.get("term") else "active"}
             for pk, p in (data.get("people") or {}).items() if str(pk) not in seen and isinstance(p, dict)]
    block = build(Roster(list(roster_rows) + extra), knock_rows, lines,
                  knock_from=data.get("knockFrom") or "0000", sales_from=data.get("salesFrom") or "0000",
                  sales_saved=saved)
    if any(not p["start"] for p in block["people"].values()):
        starts = sheet_starts(client)
        for p in block["people"].values():
            if not p["start"]:
                p["start"] = starts.get(norm(p["name"]), "")
    return block


if __name__ == "__main__":   # look-only: what the block would hold today, without OwnerVille ids
    from automations.recruiting_report.fill import _client
    c = _client()
    kr = load_knock_rows(c)
    ls, sv = load_order_lines(c)
    b = build(Roster([]), kr, ls, knock_from="0000", sales_from="0000", sales_saved=sv)
    print(json.dumps({"knock_days": len(b["knocks"]), "sale_days": len(b["sales"]),
                      "reps": len(b["people"]), "sales_saved": sv, "skipped": b["skippedLines"]}))
