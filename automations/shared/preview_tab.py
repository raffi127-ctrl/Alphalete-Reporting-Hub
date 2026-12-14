"""Hand a picture or PDF from a Lucy to the laptop session through the control
workbook, so a preview reaches Carlos in the chat instead of Slack (Carlos
2026-12-14: "Send me the preview here not on slack").

A Lucy cannot hand the laptop a file directly. The file goes into one tab of
the (private) control workbook as base64 -- the RP Shot / B2B Shot scheme: A1 a
JSON header (name, bytes, chunks, at), A2 down 45,000-character chunks (a cell
holds 50,000). The laptop reads the tab back with read() and decodes it.
Nothing is posted or texted anywhere. Only a picture or a PDF under output/
goes, so nothing else on the machine can be read out this way.

    python -m automations.shared.preview_tab output/nds_metrics/nds_team_leaderboard.png
    (lucy rerun preview_tab <path under output/>)
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTROL_SHEET = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"
TAB = "Claude Preview"
CHUNK = 45000
ALLOWED = (".png", ".jpg", ".jpeg", ".pdf")


def checked_path(path) -> Path:
    """The file, if it is a picture or PDF under output/; else ValueError."""
    p = Path(path)
    if not p.is_absolute():
        p = REPO_ROOT / p
    p = p.resolve()
    root = (REPO_ROOT / "output").resolve()
    if root not in p.parents:
        raise ValueError("only files under output/ go to the preview tab: %s" % path)
    if p.suffix.lower() not in ALLOWED:
        raise ValueError("only a picture or a PDF goes to the preview tab: %s" % p.name)
    if not p.is_file():
        raise ValueError("no such file: %s" % p)
    return p


def encode(data: bytes, name: str) -> list:
    """[[header], [chunk], ...] -- the tab's rows."""
    b64 = base64.b64encode(data).decode("ascii")
    chunks = [b64[i:i + CHUNK] for i in range(0, len(b64), CHUNK)] or [""]
    head = json.dumps({"name": name, "bytes": len(data), "chunks": len(chunks),
                       "at": dt.datetime.now().isoformat(timespec="seconds")})
    return [[head]] + [[c] for c in chunks]


def decode(rows) -> Tuple[str, bytes]:
    """(name, bytes) back from the tab's rows; ValueError when torn."""
    if not rows or not rows[0]:
        raise ValueError("the preview tab is empty")
    head = json.loads(rows[0][0])
    chunks = [(r[0] if r else "") for r in rows[1:1 + int(head["chunks"])]]
    data = base64.b64decode("".join(chunks))
    if len(data) != int(head["bytes"]):
        raise ValueError("torn preview: %d of %d bytes" % (len(data), int(head["bytes"])))
    return head["name"], data


def upload(path, tab: str = TAB, log=print) -> int:
    """Put the file in the tab (replacing what was there); -> chunk count."""
    from automations.recruiting_report import fill
    p = checked_path(path)
    rows = encode(p.read_bytes(), p.name)
    sh = fill._client().open_by_key(CONTROL_SHEET)
    try:
        ws = sh.worksheet(tab)
    except Exception:  # noqa: BLE001 -- first use: make the tab
        ws = sh.add_worksheet(title=tab, rows=len(rows) + 10, cols=1)
    if ws.row_count < len(rows):
        ws.resize(rows=len(rows) + 10)
    ws.clear()
    ws.update(values=rows, range_name="A1", value_input_option="RAW")
    log("[preview] %s (%d bytes) -> control sheet tab %r in %d chunk(s)"
        % (p.name, p.stat().st_size, tab, len(rows) - 1))
    return len(rows) - 1


def read(tab: str = TAB) -> Tuple[str, bytes]:
    """On the laptop: (name, bytes) of what the tab holds."""
    from automations.recruiting_report import fill
    ws = fill._client().open_by_key(CONTROL_SHEET).worksheet(tab)
    return decode(ws.get_all_values())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="preview_tab")
    ap.add_argument("path", help="a picture or PDF under output/")
    ap.add_argument("--tab", default=TAB)
    a = ap.parse_args(argv)
    try:
        upload(a.path, tab=a.tab)
    except ValueError as e:
        print("[preview] REFUSED: %s" % e)
        return 2
    print("=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
