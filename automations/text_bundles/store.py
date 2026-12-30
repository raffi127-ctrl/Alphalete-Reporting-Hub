"""Today's bundle folders: drop a part in, read the parts back.

    output/text_bundles/<YYYY-MM-DD>/<bundle>/<part>.json   + its pictures
    output/text_bundles/<YYYY-MM-DD>/<bundle>/SENT           once it went out
    output/text_bundles/<YYYY-MM-DD>/<bundle>/<part>.none   nothing to show today:
                                                            the ticks stop waiting for it

A part dropped twice keeps the LATEST copy (a re-run replaces, never doubles).
A part dropped after SENT is texted on its own through the outbox (late_send),
so a late report still reaches the chats instead of vanishing.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.text_bundles import config as C


def parse_token(name: str) -> Tuple[str, str]:
    rest = str(name or "")[len(C.PREFIX):]
    bundle, _, part = rest.partition(":")
    if bundle not in C.BUNDLES:
        raise ValueError("unknown text bundle %r in %r" % (bundle, name))
    known = [p[0] for p in C.BUNDLES[bundle]["parts"]]
    if part not in known:
        raise ValueError("unknown part %r for bundle %r (known: %s)" % (part, bundle, known))
    return bundle, part


def bundle_dir(bundle: str, day: dt.date) -> Path:
    return C.ROOT / day.isoformat() / bundle


def is_sent(bundle: str, day: dt.date) -> bool:
    return (bundle_dir(bundle, day) / "SENT").exists()


def mark_sent(bundle: str, day: dt.date, note: str = "") -> None:
    d = bundle_dir(bundle, day)
    d.mkdir(parents=True, exist_ok=True)
    (d / "SENT").write_text("%s %s" % (dt.datetime.now().isoformat(timespec="seconds"), note))


def reopen(bundle: str, day: dt.date) -> str:
    """Take back today's SENT so the parts still coming are KEPT for one full
    resend instead of texted alone.

    2026-12-14: Lucy 2's batch froze at 05:10, so the Morning Reports PDF went at
    7:30 with 4 of 8 pages, and the NDS pages would have gone one by one when the
    restarted batch made them. Carlos: "The morning file" -- he wanted them in the
    file. After this, drop() keeps parts like before a send. Nothing goes out
    until `--bundle <b> --send [--final]` is run by hand (the day's last tick has
    passed), and that send writes SENT again. The old marker stays, renamed."""
    p = bundle_dir(bundle, day) / "SENT"
    if not p.exists():
        return "%s: not sent today -- nothing to reopen" % bundle
    was = p.read_text().strip()
    p.rename(p.with_name("SENT.reopened-" + dt.datetime.now().strftime("%H%M%S")))
    return "%s: reopened (it went %s) -- parts now wait for a full resend" % (bundle, was)


def _fetched_marker(bundle: str, part: str, day: dt.date) -> Path:
    return bundle_dir(bundle, day) / ("%s.from_slack" % part)


def mark_fetched(bundle: str, part: str, day: dt.date, note: str = "") -> None:
    """This part was taken from Slack, not dropped by its own report."""
    d = bundle_dir(bundle, day)
    d.mkdir(parents=True, exist_ok=True)
    _fetched_marker(bundle, part, day).write_text(note or dt.datetime.now().isoformat(timespec="seconds"))


def was_fetched(bundle: str, part: str, day: dt.date) -> bool:
    return _fetched_marker(bundle, part, day).exists()


def _none_marker(bundle: str, part: str, day: dt.date) -> Path:
    return bundle_dir(bundle, day) / ("%s.none" % part)


def mark_none(bundle: str, part: str, day: dt.date, note: str = "") -> None:
    """This part has nothing to show today (e.g. Carlos's schedule on a day
    with no 1st/2nd rounds or new starts), so the ticks stop waiting for it.
    2026-12-05 the Morning Reports PDF held to its last tick (7:30) for a
    schedule page that was never coming. If the part still arrives, it is
    used like any other."""
    d = bundle_dir(bundle, day)
    d.mkdir(parents=True, exist_ok=True)
    _none_marker(bundle, part, day).write_text(
        "%s %s" % (dt.datetime.now().isoformat(timespec="seconds"), note))


def is_none(bundle: str, part: str, day: dt.date) -> bool:
    return _none_marker(bundle, part, day).exists()


def drop(name: str, text: str, images: Sequence, now: Optional[dt.datetime] = None) -> Dict:
    """Keep one part for today's bundle. Returns what happened."""
    bundle, part = parse_token(name)
    now = now or dt.datetime.now()
    day = now.date()
    imgs = [Path(p) for p in (images or []) if Path(p).exists()]
    if is_sent(bundle, day):
        if not C.BUNDLES[bundle].get("late", True):
            # config "late" False (the 1pm redo): it went without this page,
            # which is not worth a text by itself.
            return {"bundle": bundle, "part": part, "late": True, "queued": False,
                    "skipped": "%s already went today -- late pages are not texted" % bundle}
        if was_fetched(bundle, part, day):
            # The PDF already carried this part, taken from Slack because its
            # own report was late (run.fetch_tracker). This is that report
            # finally landing: the same picture, so texting it again alone
            # would be a duplicate to both chains.
            return {"bundle": bundle, "part": part, "late": True, "queued": False,
                    "skipped": "already in today's PDF (taken from Slack)"}
        return late_send(bundle, part, text, imgs, day)
    d = bundle_dir(bundle, day)
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("%s__*" % part):          # a re-run replaces its pictures
        old.unlink()
    kept = []
    for i, p in enumerate(imgs):
        dest = d / ("%s__%d%s" % (part, i, p.suffix or ".png"))
        shutil.copy(p, dest)
        kept.append(dest.name)
    (d / ("%s.json" % part)).write_text(json.dumps({
        "part": part, "at": now.isoformat(timespec="seconds"),
        "text": text or "", "images": kept}, indent=1), encoding="utf-8")
    return {"bundle": bundle, "part": part, "images": len(kept), "late": False}


def swap_picture(bundle: str, part: str, day: dt.date, data: bytes) -> str:
    """Put a corrected picture on a page that already arrived, before its PDF goes.

    2026-12-17: the NDS Tracker came without its highlights while the PDF was
    still waiting for another page. NOT drop(): a part dropped after SENT is
    texted alone to both chains, and the PDF can go while this runs. This only
    rewrites the one file in the folder, so it can never text anybody."""
    if is_sent(bundle, day):
        return "%s: already sent today -- nothing swapped" % bundle
    if not (data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff"):
        return "%s: that is not a picture -- nothing swapped" % bundle
    imgs = (parts(bundle, day).get(part) or {}).get("images") or []
    if len(imgs) != 1:
        return "%s: %r has %d picture(s) today, not one -- nothing swapped" % (bundle, part, len(imgs))
    dest = Path(imgs[0])
    was = dest.stat().st_size
    tmp = dest.with_name(dest.name + ".new")        # not *.json, not <part>__*: the folder's readers skip it
    tmp.write_bytes(data)
    tmp.replace(dest)
    return "%s: %s swapped (%d -> %d bytes)" % (bundle, part, was, len(data))


def parts(bundle: str, day: dt.date) -> Dict[str, Dict]:
    """{part: {"text", "images": [abs paths], "at"}} for what arrived today."""
    d = bundle_dir(bundle, day)
    out = {}
    for f in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 -- a torn write is a missing part
            continue
        rec["images"] = [str(d / n) for n in rec.get("images") or [] if (d / n).exists()]
        out[rec.get("part") or f.stem] = rec
    return out


def late_send(bundle: str, part: str, text: str, images: List[Path], day: dt.date) -> Dict:
    """The bundle already went out today: text this part by itself to the
    bundle's chats, through the outbox like any other report."""
    from automations.b2b_dispositions import run as bd_run
    from automations.b2b_dispositions import text_post as tp
    from automations.day_orchestrator import text_outbox as tob
    if not images and not (text or "").strip():
        return {"bundle": bundle, "part": part, "late": True, "queued": False}
    only = C.GROUP_ONLY.get((bundle, part))
    kinds = [C.group_kind(C.late_kind(bundle), g) for g in only] if only else [C.late_kind(bundle)]
    for k in kinds:                  # a page some chats never get stays theirs when late too
        spec = {"kind": k, "title": text or "",
                "text": "" if images else (text or ""),
                "by_campaign": {C.TEXT_CAMPAIGN: [str(p) for p in images]}}
        mp = tp.write_manifest(spec, bd_run.OUTPUT_DIR / day.isoformat(),
                               "%s-%s-%s" % (spec["kind"], part, dt.datetime.now().strftime("%H%M%S")))
        tob.drop(mp, by="text_bundles", day=day.isoformat())
    return {"bundle": bundle, "part": part, "late": True, "queued": True, "kinds": kinds}
