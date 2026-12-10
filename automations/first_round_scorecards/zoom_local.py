"""1st rounds recorded LOCALLY with Zoom (not Fathom): grade them from Drive.

Why (Megan, 2026-12-10): Raf's office interviews in breakout rooms on ONE
Zoom link; Fathom can't record breakout rooms, so Valentina and Vicky record
each room with Zoom on their own computer and upload it to Drive. Those
interviews are saved but never scored.

What a local Zoom recording folder looks like (Mavi's, 2026-12-02):
    videoN<magic>.mp4 / audioN<magic>.m4a / videoN<magic>.vtt, N = 1, 2, ...
    recording.conf, chat.txt
Each part N is ONE interview (the interviewer stops/starts per slot), and
Zoom already wrote its transcript in the .vtt -- no transcribing needed.
The .vtt has NO speaker names, so the grader is told the transcript is
unlabeled and the interviewer is whoever runs the script.

TEST ONLY for now: grades every part of one Drive folder and sends the
result to Eve's DM. Nothing goes to a channel, nothing is saved.

    python -m automations.first_round_scorecards.zoom_local --folder <drive id>
    python -m automations.first_round_scorecards.zoom_local --folder <id> --post   # + Eve's DM
"""
from __future__ import annotations

import argparse
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Tuple

UNLABELED = ("NONE - this transcript comes from a local Zoom recording and has no "
             "speaker names (every line starts with '?'). The interviewer is the "
             "person running the call and reading the hiring script; anyone answering "
             "her is an applicant. Tell them apart by what they say.")

_PART = re.compile(r"^video(\d+?)(\d{6,})\.vtt$")
_CUE = re.compile(r"^(\d{2}):(\d{2}):(\d{2})[.,]\d+\s+-->")


def part_number(name: str, magic: str = "") -> int:
    """'video11619521492.vtt' with magic '619521492' -> 11."""
    if magic and name.startswith("video") and name.endswith(magic + ".vtt"):
        n = name[len("video"):-len(magic + ".vtt")]
        return int(n) if n.isdigit() else 0
    m = _PART.match(name)
    return int(m.group(1)) if m else 0


def vtt_lines(text: str) -> List[str]:
    """WEBVTT cues -> '[HH:MM:SS] ?: text', the shape grade.py reads."""
    out, stamp, buf = [], None, []

    def flush():
        if stamp and buf:
            out.append(f"[{stamp}] ?: {' '.join(buf).strip()}")

    for raw in text.splitlines():
        line = raw.strip()
        m = _CUE.match(line)
        if m:
            flush()
            stamp, buf = f"{m.group(1)}:{m.group(2)}:{m.group(3)}", []
        elif line and stamp and line != "WEBVTT" and not line.isdigit():
            buf.append(line)
        elif not line:
            flush()
            stamp, buf = None, []
    flush()
    return out


def parts(folder: str) -> List[Tuple[int, str, str]]:
    """[(N, file name, file id)] of the .vtt transcripts in a Drive folder."""
    import json
    from automations.first_round_scorecards import drive_auth
    svc = drive_auth.service()
    q = f"'{folder}' in parents and trashed=false"
    files, tok = [], None
    while True:
        r = svc.files().list(q=q, fields="nextPageToken,files(id,name)", pageSize=200,
                             pageToken=tok, supportsAllDrives=True,
                             includeItemsFromAllDrives=True).execute()
        files += r.get("files", [])
        tok = r.get("nextPageToken")
        if not tok:
            break
    magic = ""
    conf = next((f for f in files if f["name"] == "recording.conf"), None)
    if conf:
        try:
            magic = str(json.loads(svc.files().get_media(fileId=conf["id"]).execute()
                                   .decode("utf-8", "replace")).get("magic_number", ""))
        except Exception:
            magic = ""
    out = [(part_number(f["name"], magic), f["name"], f["id"])
           for f in files if f["name"].endswith(".vtt")]
    return sorted(out)


def _text(file_id: str) -> str:
    from automations.first_round_scorecards import drive_auth
    return drive_auth.service().files().get_media(fileId=file_id).execute().decode("utf-8", "replace")


def grade_part(file_id: str, owner: str) -> Dict:
    from automations.first_round_scorecards import grade
    lines = vtt_lines(_text(file_id))
    if len(lines) < 5:
        return {"error": f"too short to grade ({len(lines)} lines)"}
    try:
        res = grade.grade("\n".join(lines), interviewer_speaker=UNLABELED, owner=owner)
    except Exception as e:  # one bad part never stops the test
        return {"error": f"{type(e).__name__}: {str(e)[:150]}"}
    return {"result": res, "score": grade.score(res), "lines": len(lines),
            "length": lines[-1][1:9]}


def summary(folder: str, graded: List[Tuple[int, str, Dict]]) -> str:
    from automations.first_round_scorecards import grade
    q = {k: question for k, question, _ in grade.ITEMS}
    head = (f":test_tube: *TEST – Zoom local recordings graded by Lucy* (only you see this)\n"
            f"Drive folder `{folder}` · {len(graded)} parts")
    rows = []
    for n, name, g in graded:
        if "error" in g:
            rows.append(f"*Part {n}* – not graded: {g['error']}")
            continue
        s, r = g["score"], g["result"]
        who = r.get("interviewer_name") or "name not said"
        bad = [q.get(k, k) for k in s["missed"]]
        rows.append(f"*Part {n}* – *{s['score']}/100* · interviewer: {who} · "
                    f"{g['lines']} lines, ~{g['length']} long\n"
                    + ("\n".join(f"   • {b}" for b in bad) if bad else "   • nothing missed"))
    return head + "\n\n" + "\n\n".join(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--folder", required=True, help="Drive folder id of one local Zoom recording")
    ap.add_argument("--owner", default="", help="office owner, picks the office's script (blank = default)")
    ap.add_argument("--only", type=int, default=0, help="grade only part N")
    ap.add_argument("--post", action="store_true", help="send the result to Eve's DM")
    a = ap.parse_args(argv)
    found = parts(a.folder)
    if a.only:
        found = [p for p in found if p[0] == a.only]
    print(f"{len(found)} transcript part(s): " + ", ".join(n for _, n, _ in found))
    if not found:
        return 1
    with ThreadPoolExecutor(max_workers=4) as pool:
        res = list(pool.map(lambda p: grade_part(p[2], a.owner), found))
    graded = [(n, name, g) for (n, name, _), g in zip(found, res)]
    text = summary(a.folder, graded)
    print(text)
    if a.post:
        from automations.shared import slack_metrics_post as smp
        from automations.first_round_scorecards import run as r
        cl = smp._client()
        cl.chat_postMessage(channel=r._dm_channel(cl), text=text)
        print("sent to Eve's DM")
    return 0 if all("error" not in g for _, _, g in graded) else 1


if __name__ == "__main__":
    sys.exit(main())
