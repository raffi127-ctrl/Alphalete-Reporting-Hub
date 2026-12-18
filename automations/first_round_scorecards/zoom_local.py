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
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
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
        r = svc.files().list(q=q, fields="nextPageToken,files(id,name,size)", pageSize=200,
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
    if out:
        return sorted(out)
    # No Zoom transcript: one audio file per interview (Valentina, 12/7-12/9:
    # phone voice memos 'Potosí 57.m4a'), transcribed here with whisper.
    audio = sorted(pick_audio(files), key=lambda f: _natural(f["name"]))
    return [(i, f["name"], f["id"]) for i, f in enumerate(audio, 1)]


MIN_AUDIO_BYTES = 1_000_000   # under ~1 min: a Zoom stop/start blip, not an interview


def pick_audio(files: List[Dict]) -> List[Dict]:
    """The audio files worth grading. Vicky's folder (12/8-12/9) is a Zoom
    recording with NO .vtt: videoN<magic>.mp4 + audioN<magic>.m4a are the SAME
    interview, so the video is dropped when its audio is there (else each
    interview is graded twice). Files under MIN_AUDIO_BYTES are the few-second
    parts Zoom makes on a quick stop/start (29 KB, 115 KB, 153 KB...)."""
    names = {f["name"].lower() for f in files}
    out = []
    for f in files:
        n = f["name"].lower()
        if not n.endswith(AUDIO_EXTS):
            continue
        if n.startswith("video") and n.endswith(".mp4") \
                and "audio" + n[len("video"):-len(".mp4")] + ".m4a" in names:
            continue
        # a WhatsApp voice note packs a 6 min interview in 0.9 MB (12/15)
        least = MIN_AUDIO_BYTES // 4 if n.endswith((".ogg", ".opus")) else MIN_AUDIO_BYTES
        if f.get("size") and int(f["size"]) < least:
            continue
        out.append(f)
    return out


AUDIO_EXTS = (".m4a", ".mp3", ".wav", ".aac", ".mp4", ".mov", ".ogg", ".opus")
# faster-whisper: pip-only (decodes m4a itself, no ffmpeg / brew), runs on the
# Macs and on Windows. 12/10 Lucy 1 had the old whisper model file but no
# whisper-cli, so the brew route isn't something every Lucy has.
WHISPER_SIZE = "small.en"
_WHISPER_LOCK = threading.Lock()      # one whisper at a time: it uses every core
_MODEL = None


def _stamp(sec: float) -> str:
    h, rem = divmod(int(sec), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}.{int((sec % 1) * 1000):03d}"


def _natural(name: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def _text(file_id: str) -> str:
    return _bytes(file_id).decode("utf-8", "replace")


def _bytes(file_id: str) -> bytes:
    from automations.first_round_scorecards import drive_auth
    return drive_auth.service().files().get_media(fileId=file_id).execute()


def _decode(path: Path):
    """Audio file -> 16 kHz mono float32 array, decoded here instead of inside
    faster-whisper: its decoder passes an argument older PyAV versions don't
    know (Eve's Windows venv, 12/10: "open() got an unexpected keyword argument
    'metadata_errors'"). This works on old and new PyAV alike."""
    import av
    import numpy as np
    rs = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
    chunks = []

    def add(out):
        for f in (out if isinstance(out, list) else [out] if out is not None else []):
            chunks.append(f.to_ndarray().reshape(-1))

    with av.open(str(path)) as c:
        for frame in c.decode(audio=0):
            add(rs.resample(frame))
    try:
        add(rs.resample(None))          # flush (newer PyAV)
    except Exception:
        pass
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def hear(audio, model=None) -> List[Tuple[float, float, str]]:
    """16 kHz audio -> [(start s, end s, text)], one whisper at a time.
    model = another loaded whisper (uploaded.speed_test), else the usual one."""
    global _MODEL
    from automations.shared import pkg
    fw = pkg.ensure("faster_whisper", "faster-whisper")
    with _WHISPER_LOCK:
        if model is None and _MODEL is None:
            _MODEL = fw.WhisperModel(WHISPER_SIZE, device="cpu", compute_type="int8")
        segments, _ = (model or _MODEL).transcribe(audio, language="en", vad_filter=True)
        return [(x.start, x.end, x.text.strip()) for x in segments if x.text.strip()]


def transcribe(file_id: str, name: str) -> str:
    """Audio file on Drive -> WEBVTT text, with a local whisper (free, no API)."""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / ("in" + Path(name).suffix.lower())
        src.write_bytes(_bytes(file_id))
        cues = [f"{_stamp(a)} --> {_stamp(b)}\n{t}" for a, b, t in hear(_decode(src))]
    return "WEBVTT\n\n" + "\n\n".join(cues) + "\n"


def grade_part(file_id: str, owner: str, name: str = "") -> Dict:
    from automations.first_round_scorecards import grade
    try:
        text = (transcribe(file_id, name) if name.lower().endswith(AUDIO_EXTS)
                else _text(file_id))
    except Exception as e:
        return {"error": f"could not transcribe: {type(e).__name__}: {str(e)[:150]}"}
    lines = vtt_lines(text)
    if len(lines) < 5:
        return {"error": f"too short to grade ({len(lines)} lines)"}
    try:
        # Valentina is graded on the new script (Megan 2026-12-14)
        res = grade.grade_checked("\n".join(lines), interviewer_speaker=UNLABELED, owner=owner,
                                  who=lambda r: r.get("interviewer_name") or "")
    except Exception as e:  # one bad part never stops the test
        return {"error": f"{type(e).__name__}: {str(e)[:150]}"}
    return {"result": res, "score": grade.score(res), "lines": len(lines),
            "length": lines[-1][1:9]}


def summary(folder: str, graded: List[Tuple[int, str, Dict]]) -> str:
    from automations.first_round_scorecards import grade
    q = {k: question for k, question, _ in grade.ALL_ITEMS}
    head = (f":test_tube: *TEST – local recordings (Zoom or phone) graded by Lucy* (only you see this)\n"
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
    if any(n.lower().endswith(AUDIO_EXTS) for _, n, _ in found):
        # install once BEFORE the threads: 4 parallel pip installs collided on
        # Lucy 1 (12/10, parts 2 and 3 "installing it failed")
        from automations.shared import pkg
        pkg.ensure("faster_whisper", "faster-whisper")
    with ThreadPoolExecutor(max_workers=4) as pool:
        res = list(pool.map(lambda p: grade_part(p[2], a.owner, p[1]), found))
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
