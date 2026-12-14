"""Find each new start's photo ID on a scanned page, crop it, check the crop.

THE BATCH (charter-onboarding-map.md, "Government ID from reception"): one
CamScanner page can hold a driver's license AND a Social Security card, or two
people. Charter's Government ID row takes the photo ID only (Megan 11/30), so
the page is never uploaded whole -- an SS number does not go to Charter.

Two looks per ID, on purpose:
  1. the PAGE: every document on it, its kind, the name printed on it and a box
     around it;
  2. the CROP: is this one whole photo ID, whose name, and is any other document
     showing in it.
Only a crop that passes the second look on its own is returned as uploadable.
The model's box is a guess; the second look is what makes it safe to use.

Names are matched in code, never by the model's say-so: the family name on the
card must carry the OBCL's last name (or the reverse, for two-surname names)
and the OBCL first name must be one of the card's given names, or a near-miss
of the first one. Two candidates that both fit = nobody (never guess whose ID).
"""
from __future__ import annotations

import base64
import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence

from automations.charter_uploads import config as C

KINDS = ["drivers_license", "state_id", "passport", "learner_permit",
         "social_security_card", "birth_certificate", "other"]

PAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "documents": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": KINDS},
                    "given_names": {"type": "string"},
                    "family_name": {"type": "string"},
                    "x0": {"type": "integer"}, "y0": {"type": "integer"},
                    "x1": {"type": "integer"}, "y1": {"type": "integer"},
                    "rotate_clockwise": {"type": "integer",
                                         "enum": [0, 90, 180, 270]},
                    "whole_card_visible": {"type": "boolean"},
                },
                "required": ["kind", "given_names", "family_name", "x0", "y0",
                             "x1", "y1", "rotate_clockwise",
                             "whole_card_visible"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["documents"],
    "additionalProperties": False,
}

PAGE_PROMPT = """This is one page of a scanned batch of new employees' identity documents.
List EVERY identity document on the page (driver's licenses, state IDs, passports,
learner permits, Social Security cards, birth certificates, anything else).

For each one give:
- kind
- given_names and family_name exactly as printed on the document (cards often print
  the family name first, e.g. "1 SMITH  2 JOHN ALLEN" -> family_name "SMITH",
  given_names "JOHN ALLEN"). Leave a generational suffix (JR, III) out of family_name.
- a box around the WHOLE card/document: x0,y0 = top-left and x1,y1 = bottom-right,
  in thousandths of the page width (x) and page height (y), 0-1000, measured on the
  image as you see it.
- rotate_clockwise: degrees to turn the cropped card clockwise so its text reads
  upright (0 if it already does).
- whole_card_visible: false only if part of the card's printed content (photo, name,
  number, dates) is cut off by the page. A scan cropped right at the card's edges,
  so the card fills the page, IS whole.
Do not invent documents. A page with none returns an empty list."""

CROP_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": KINDS},
        "given_names": {"type": "string"},
        "family_name": {"type": "string"},
        "whole_card_visible": {"type": "boolean"},
        "other_document_visible": {"type": "boolean"},
        "reads_upright": {"type": "boolean"},
    },
    "required": ["kind", "given_names", "family_name", "whole_card_visible",
                 "other_document_visible", "reads_upright"],
    "additionalProperties": False,
}

CROP_PROMPT = """This image should show exactly ONE identity document, cropped from a scan.
- kind: what the main document is.
- given_names / family_name: as printed on it (family name without JR/III).
- whole_card_visible: is all of that document's printed content (photo, name, number,
  dates) inside the image? A crop that ends right at the card's edge counts as whole;
  only missing content counts as cut off.
- other_document_visible: is any part of a DIFFERENT document (another card, a Social
  Security card, a second person's ID) visible in the image, even a strip of it?
- reads_upright: does its text read the right way up?"""


# --- talking to Claude --------------------------------------------------------
def _client():
    import anthropic
    from automations.brand_audit import credentials
    return anthropic.Anthropic(api_key=credentials.anthropic_api_key())


def _jpeg_b64(img) -> str:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=90)
    return base64.standard_b64encode(buf.getvalue()).decode()


def _ask(img, prompt: str, schema: dict, client=None) -> dict:
    """One structured answer about one image. Raises on a refusal or bad JSON."""
    client = client or _client()
    resp = client.beta.messages.create(
        model=C.MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "high",
                       "format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64",
                                         "media_type": "image/jpeg",
                                         "data": _jpeg_b64(img)}},
            {"type": "text", "text": prompt},
        ]}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("the model declined to read this image")
    text = next((b.text for b in resp.content if b.type == "text"), "")
    return json.loads(text)


# --- names --------------------------------------------------------------------
from automations.charter_uploads.names import match, name_fits  # noqa: E402,F401


# --- cropping -----------------------------------------------------------------
def _box(d: dict):
    """(x0, y0, x1, y1) as fractions of the page, corners in order."""
    return (min(d["x0"], d["x1"]) / 1000, min(d["y0"], d["y1"]) / 1000,
            max(d["x0"], d["x1"]) / 1000, max(d["y0"], d["y1"]) / 1000)


def padded(d: dict, others: Sequence[dict] = (), pad: float = C.CROP_PAD,
           inset: float = 0.0):
    """The card's box with a margin, never reaching into a neighbour.

    Page 1 of 12/7 had the license on the top half and the SS card starting
    one percent below it: a plain margin put a strip of the SS card in the
    crop. So the margin stops halfway to any neighbouring document. With
    `inset`, a side that faces a neighbour is pulled INSIDE the card's own box
    by that much instead (Aimar Welsh 12/7: green card and license touching,
    and the model's boxes a hair off -- a card's printed content never runs to
    its very edge, so a thin inset loses nothing)."""
    if inset:
        x0, y0, x1, y1 = _box(d)
        X0, Y0, X1, Y1 = padded(d, others, pad)
        for o in others:
            ox0, oy0, ox1, oy1 = _box(o)
            ox, oy = ox0 < x1 and ox1 > x0, oy0 < y1 and oy1 > y0
            if ox and oy0 >= y1 - 0.02:
                Y1 = y1 - inset
            if ox and oy1 <= y0 + 0.02:
                Y0 = y0 + inset
            if oy and ox0 >= x1 - 0.02:
                X1 = x1 - inset
            if oy and ox1 <= x0 + 0.02:
                X0 = x0 + inset
        return X0, Y0, X1, Y1
    x0, y0, x1, y1 = _box(d)
    X0, Y0, X1, Y1 = max(0, x0 - pad), max(0, y0 - pad), min(1, x1 + pad), \
        min(1, y1 + pad)
    for o in others:
        ox0, oy0, ox1, oy1 = _box(o)
        overlaps_x = ox0 < x1 and ox1 > x0
        overlaps_y = oy0 < y1 and oy1 > y0
        if overlaps_x and oy0 >= y1 - 0.01:            # neighbour below
            Y1 = min(Y1, max(y1, (y1 + oy0) / 2))
        if overlaps_x and oy1 <= y0 + 0.01:            # above
            Y0 = max(Y0, min(y0, (oy1 + y0) / 2))
        if overlaps_y and ox0 >= x1 - 0.01:            # right
            X1 = min(X1, max(x1, (x1 + ox0) / 2))
        if overlaps_y and ox1 <= x0 + 0.01:            # left
            X0 = max(X0, min(x0, (ox1 + x0) / 2))
    return X0, Y0, X1, Y1


def crop(img, d: dict, others: Sequence[dict] = (), pad: float = C.CROP_PAD,
         inset: float = 0.0):
    w, h = img.size
    x0, y0, x1, y1 = padded(d, others, pad, inset)
    out = img.crop((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)))
    rot = int(d.get("rotate_clockwise") or 0) % 360
    if rot:
        out = out.rotate(-rot, expand=True)       # PIL turns counter-clockwise
    return out


@dataclass
class Found:
    """One photo ID matched to one person (or refused, with why)."""
    person: object
    page: str
    path: Optional[Path] = None
    ok: bool = False
    why: str = ""
    card: dict = field(default_factory=dict)


def read_page(path: Path, client=None, cache_dir: Optional[Path] = None
              ) -> List[dict]:
    """Every document on one page. Kept in `cache_dir` so the every-15-minute
    re-runs (and a re-run after a fix) never pay to read a page twice."""
    from PIL import Image
    cached = cache_dir / f"{path.stem}.json" if cache_dir else None
    if cached and cached.exists():
        return json.loads(cached.read_text())["documents"]
    img = Image.open(path)
    img.load()
    docs = _ask(img, PAGE_PROMPT, PAGE_SCHEMA, client=client)["documents"]
    if cached:
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps({"documents": docs}, indent=1))
    return docs


def check_crop(img, person, client=None) -> str:
    """'' when the crop is uploadable for `person`, else what is wrong."""
    a = _ask(img, CROP_PROMPT, CROP_SCHEMA, client=client)
    if a["kind"] not in C.PHOTO_ID_KINDS:
        return f"the crop is a {a['kind']}, not a photo ID"
    if not a["whole_card_visible"]:
        return "the crop cuts off part of the card"
    if a["other_document_visible"]:
        return "another document shows in the crop"
    if not a["reads_upright"]:
        return "the crop is not upright"
    if not name_fits(person.first, person.last, a["given_names"],
                     a["family_name"]):
        return (f"the crop reads {a['given_names']} {a['family_name']}, "
                f"not {person.first} {person.last}")
    return ""


# What to try when the first crop fails its second look, in order; the first
# that passes is used. The check itself still has to pass, so a crop that got
# too tight is refused ("cuts off part of the card"), never uploaded.
#
# ANOTHER DOCUMENT SHOWING (Katy Gossett 2026-12-14, license over her SS card):
# pulling only the shared edge in (inset) was not enough -- 1.5% still showed
# the other card, 3% cut her license off -- but the card's own box trimmed 1%
# on EVERY side passed. Megan: "you should retry katy's automatically".
RETRY_OTHER_DOC = ({"inset": 0.015}, {"pad": -0.01}, {"pad": -0.02})
# Anything else (usually a box a little tight on a tilted card): wider.
RETRY_OTHER = ({"pad": C.CROP_PAD * 2},)


def _retry_crop(img, d: dict, others, person, why: str, *, client=None):
    """(crop, '') from the first retry that passes, else (last crop, why).
    A neighbour's margin rule (padded) still applies to every try."""
    ladder = RETRY_OTHER_DOC if "another document" in why else RETRY_OTHER
    if not others:
        ladder = [kw for kw in ladder if "inset" not in kw]   # no edge to pull
    c, last = None, ""
    for kw in ladder:
        c = crop(img, d, others, **kw)
        last = check_crop(c, person, client=client)
        if not last:
            return c, ""
    return c, (why if not last or last == why else f"{why}; retried: {last}")


def find_ids(pages: Sequence[Path], people: Sequence, out_dir: Path, *,
             client=None, log=print, workers: int = 6) -> List[Found]:
    """Every person in `people` whose photo ID is on these pages.

    `people` carry .first/.last (and .name). Returns one Found per person that
    was seen on a page -- ok=True with a checked crop at .path, or ok=False with
    the reason. People never seen are simply not in the list."""
    from concurrent.futures import ThreadPoolExecutor
    from PIL import Image
    client = client or _client()
    out_dir.mkdir(parents=True, exist_ok=True)

    def one(path):
        try:
            return path, read_page(path, client=client,
                                   cache_dir=out_dir / "reads"), ""
        except Exception as e:                              # noqa: BLE001
            return path, [], f"{type(e).__name__}: {str(e)[:120]}"

    with ThreadPoolExecutor(max_workers=workers) as ex:
        read = list(ex.map(one, pages))

    cards = []                       # (person, page, doc, its neighbours)
    for path, docs, err in read:
        if err:
            log(f"  {path.name}: could not read ({err})")
        for d in docs:
            if d["kind"] not in C.PHOTO_ID_KINDS:
                continue
            p = match(d["given_names"], d["family_name"], people)
            if p is None:
                continue
            cards.append((p, path, d, [o for o in docs if o is not d]))

    found: dict = {}
    for p, path, d, others in cards:
        key = p.name
        if key in found and found[key].ok:
            continue                 # one good ID per person is enough
        f = Found(person=p, page=path.name, card=d)
        if not d.get("whole_card_visible", True):
            f.why = "the card runs off the page"
            found.setdefault(key, f)
            continue
        img = Image.open(path)
        img.load()
        c = crop(img, d, others)
        why = check_crop(c, p, client=client)
        if why:
            c, why = _retry_crop(img, d, others, p, why, client=client)
        if why:
            f.why = why
        else:
            safe = "".join(ch for ch in p.name if ch.isalnum() or ch in " -")
            f.path = out_dir / f"{safe.strip().replace(' ', '_')}_ID.jpg"
            c.convert("RGB").save(f.path, "JPEG", quality=92)
            f.ok = True
        found[key] = f
    return list(found.values())
