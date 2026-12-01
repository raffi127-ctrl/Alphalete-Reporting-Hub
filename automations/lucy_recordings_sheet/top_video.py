"""One rep's best 2nd-round recordings, joined into ONE video on a black
background, ready to drop into Loom (Raf, Slack 2026-12-01: "top 10 highest
ranked 2nd rd recordings from Tiffani ... a video with a black background so I
upload them to loom").

Runs on LUCY 1 only: the audio lives in ~/2nd-rd-audits/processed and the
scores come from the audit bot (same bot_export.py the sheet uses, so the
sender fix and the duplicate guard apply here too).

    python -m automations.lucy_recordings_sheet.top_video --rep "Tiffani Brown" --dry-run
    python -m automations.lucy_recordings_sheet.top_video --rep "Tiffani Brown"

Without --dry-run it builds output/top_recordings/<rep>-top<N>-<date>.mp4 and
sends it, with the list, to Eve's DM as Lucy (--slack-to to change). Loom
upload stays by hand (Raf's Loom account: Maud has it).
"""
from __future__ import annotations

import argparse
import datetime as dt
import shutil
import subprocess
import sys
from pathlib import Path

from automations.lucy_recordings_sheet.run import (
    BOT_ROOT, CT, apply_guard, load_bot_export, log, norm)

PROCESSED = BOT_ROOT / "processed"
OUT_DIR = Path(__file__).resolve().parents[2] / "output" / "top_recordings"
EVE = "U088E2KJEV8"


def _ffmpeg() -> str:
    found = shutil.which("ffmpeg") or next(
        (p for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg") if Path(p).exists()), None)
    if not found:
        raise SystemExit("ffmpeg not found on this machine")
    return found


def _num(score):
    try:
        return float(score)
    except (TypeError, ValueError):
        return None


def _when(ts: str) -> dt.datetime | None:
    """The bot's ts is ISO text ('2026-11-18T15:14:...'); a bare epoch also works."""
    try:
        return dt.datetime.fromisoformat((ts or "")[:19])
    except ValueError:
        pass
    try:
        return dt.datetime.fromtimestamp(float(ts), CT)
    except (TypeError, ValueError):
        return None


def pick(records: list, names: dict, rep: str, top: int) -> list:
    """The rep's scored recordings that count, best first (newest wins a tie)."""
    want = norm(rep)
    mine = [r for r in records
            if want and want in norm(names.get(r.get("uid") or "", ""))
            and _num(r.get("score")) is not None]
    mine.sort(key=lambda r: (_num(r["score"]), r.get("ts") or ""), reverse=True)
    return mine[:top]


def list_text(rep: str, rows: list, total: int) -> str:
    lines = ["*%s · top %d 2nd round recordings* (of %d scored)" % (rep, len(rows), total),
             "In this order in the video:"]
    for i, r in enumerate(rows, 1):
        w = _when(r.get("ts"))
        mins = (r.get("seconds") or 0) / 60
        lines.append("%d. %s · score %s · %d min" % (
            i, "%s %d" % (w.strftime("%b"), w.day) if w else "?",
            r["score"], round(mins)))
    return "\n".join(lines)


def build_video(files: list, out: Path) -> None:
    """Black 1280x720 picture + the recordings back to back, 2 s of silence between."""
    cmd = [_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
           "-f", "lavfi", "-i", "color=c=black:s=1280x720:r=2"]
    for f in files:
        cmd += ["-i", str(f)]
    parts = []
    for i in range(len(files)):
        parts.append("[%d:a]aresample=44100,aformat=channel_layouts=mono,apad=pad_dur=2[a%d]"
                     % (i + 1, i))
    graph = ";".join(parts) + ";" + "".join("[a%d]" % i for i in range(len(files))) \
        + "concat=n=%d:v=0:a=1[a]" % len(files)
    cmd += ["-filter_complex", graph, "-map", "0:v", "-map", "[a]", "-shortest",
            "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if r.returncode != 0:
        raise SystemExit("ffmpeg failed:\n" + (r.stderr or "")[-3000:])


def send(target: str, text: str, video: Path) -> None:
    from automations.shared.slack_metrics_post import _client
    client = _client()
    channel = target
    if target.startswith("U"):
        channel = client.conversations_open(users=target)["channel"]["id"]
    client.files_upload_v2(channel=channel, file=str(video), filename=video.name,
                           title=video.stem, initial_comment=text)
    log("sent %s to %s" % (video.name, target))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rep", required=True, help="who sent the recordings, e.g. 'Tiffani Brown'")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--slack-to", default=EVE, help="user or channel id to send the video to")
    ap.add_argument("--from-json", help="saved bot_export.py output (testing)")
    ap.add_argument("--dry-run", action="store_true", help="print the list, build nothing")
    ap.add_argument("--text-only", action="store_true",
                    help="send only the list to --slack-to, no video (the video already went)")
    a = ap.parse_args(argv)

    export = load_bot_export(a.from_json)
    kept, _ = apply_guard(export["records"])
    names = export["names"]
    total = len(pick(kept, names, a.rep, 10 ** 6))
    rows = pick(kept, names, a.rep, a.top)
    log("%s: %d scored recording(s) that count; taking %d" % (a.rep, total, len(rows)))
    text = list_text(a.rep, rows, total)
    print(text)
    for r in rows:
        print("   ", r.get("file"), "OK" if (PROCESSED / r["file"]).exists() else "MISSING")
    if not rows:
        raise SystemExit("no scored recordings for %r" % a.rep)
    if a.dry_run:
        return 0
    if a.text_only:
        from automations.shared.slack_metrics_post import _client
        client = _client()
        channel = a.slack_to
        if channel.startswith("U"):
            channel = client.conversations_open(users=channel)["channel"]["id"]
        client.chat_postMessage(channel=channel, text=text, unfurl_links=False)
        log("sent the list (no video) to %s" % a.slack_to)
        return 0
    files = [PROCESSED / r["file"] for r in rows]
    missing = [f.name for f in files if not f.exists()]
    if missing:
        raise SystemExit("audio missing in %s: %s" % (PROCESSED, ", ".join(missing)))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / ("%s-top%d-%s.mp4" % (norm(a.rep).replace(" ", "-"), len(rows),
                                          dt.datetime.now(CT).strftime("%Y-%m-%d")))
    log("building %s from %d recording(s)" % (out.name, len(files)))
    build_video(files, out)
    log("video ready: %s (%.0f MB)" % (out, out.stat().st_size / 1e6))
    send(a.slack_to, text, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
