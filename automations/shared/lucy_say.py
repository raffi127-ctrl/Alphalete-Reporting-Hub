"""Say something in Slack AS LUCY, from a Lucy, by hand.

    lucy rerun lucy_say --users U04G5HJBGFN,U088E2KJEV8 --text "short note"
    lucy rerun lucy_say --channel C07J46MQNUX --text-b64 <base64 of the text>

NO `--` BEFORE THE FLAGS: the queue hands it straight to argparse, which then
reads everything after it as positionals (first run, 2026-12-02 14:49). A
stray one is dropped here anyway.

WHY: a message about the Hub's own work should come from Lucy, not from
whoever's laptop ran the command (Carlos 2026-12-02: "the slack message
should come from you not me"). Only a Lucy holds Lucy's token, and the only
way to run code on a Lucy by hand is the control queue -- so this is the
queue-shaped way to post one message. Group DM (several --users) or one
channel; text inline, or base64 so line breaks and quotes survive the Sheet
round-trip untouched. --file attaches a file out of the repo (Megan 2026-12-02:
"I need the full script ... not just partial"). --zip attaches a repo FOLDER
as a zip, --zip-as naming the folder inside it (Nico 2026-12-04: his Mac had
no agent pulling the Lucy Optix files, so Lucy hands him the folder).

AS LUCY OR NOT AT ALL: assert_posting_as_lucy runs first, so a laptop with a
person's token in the Lucy slot posts nothing.

Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import argparse
import base64
import sys
from typing import List, Optional


# Slack can't tell a .gs file from bytes: it shows "Binary", no preview, and
# Megan can't open it (2026-12-04, the relay script). Sent as a snippet it
# opens as text with a copy button. Unknown text files go as plain "text".
_SNIPPET_TYPES = {".gs": "javascript", ".js": "javascript", ".py": "python",
                  ".json": "json", ".md": "markdown", ".html": "html",
                  ".css": "css", ".sh": "shell", ".txt": "text", ".csv": "csv"}
# Never a snippet, even if the first bytes happen to read as text (a --zip of
# small stored files can).
_ALWAYS_BINARY = {".zip", ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".xlsx", ".docx"}


def snippet_type(path) -> Optional[str]:
    """Slack snippet type for a text file, or None for a real binary (a PNG,
    a PDF) that Slack previews on its own."""
    suffix = path.suffix.lower()
    if suffix in _ALWAYS_BINARY:
        return None
    st = _SNIPPET_TYPES.get(suffix)
    if st:
        return st
    try:
        path.read_bytes()[:8192].decode("utf-8")
    except UnicodeDecodeError:
        return None
    return "text"


def _text(a) -> str:
    if a.text_b64:
        return base64.b64decode(a.text_b64.encode("ascii")).decode("utf-8")
    return a.text or ""


def _zip_folder(folder, inner_name: str):
    """Zip a repo folder into a temp file: every file inside it, under one
    top-level folder named inner_name, nothing from git or the OS."""
    import tempfile
    import zipfile
    from pathlib import Path
    out = Path(tempfile.mkdtemp(prefix="lucy-say-")) / (inner_name + ".zip")
    files = sorted(p for p in folder.rglob("*")
                   if p.is_file() and ".git" not in p.parts and p.name != ".DS_Store")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, "%s/%s" % (inner_name, p.relative_to(folder).as_posix()))
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", default="", help="Slack user ids, comma-separated: one group DM")
    ap.add_argument("--channel", default="", help="a channel or DM id instead of --users")
    ap.add_argument("--text", default="")
    ap.add_argument("--text-b64", default="", help="the text, base64 (line breaks survive the queue)")
    ap.add_argument("--file", default="", help="a file to attach, path relative to the repo (e.g. resources/icd-alerts-relay.gs)")
    ap.add_argument("--zip", default="", help="a repo folder to attach as a zip (e.g. automations/icd_alerts/optix_extension)")
    ap.add_argument("--zip-as", default="", help="the folder name inside the zip (default: the folder's own name)")
    ap.add_argument("--dry-run", action="store_true")
    argv = [x for x in (sys.argv[1:] if argv is None else list(argv)) if x != "--"]
    a = ap.parse_args(argv)
    text = _text(a).strip()
    users = [u.strip() for u in a.users.split(",") if u.strip()]
    if not text or not (users or a.channel):
        print("✗ need --text/--text-b64 and --users or --channel")
        return 2
    from pathlib import Path
    repo = Path(__file__).resolve().parents[2]
    path = None
    if a.file:
        path = repo / a.file
        if not path.is_file():
            print("✗ no such file in the repo: %s" % a.file)
            return 2
    if a.zip:
        folder = repo / a.zip
        if not folder.is_dir():
            print("✗ no such folder in the repo: %s" % a.zip)
            return 2
        path = _zip_folder(folder, a.zip_as or folder.name)
    print("to: %s%s\n---\n%s\n---" % (a.channel or ", ".join(users), (" + file %s" % path.name) if path else "", text))
    if a.dry_run:
        print("DRY RUN -- nothing sent")
        return 0
    from automations.icd_alerts.post import assert_posting_as_lucy
    from automations.shared import slack_metrics_post as smp
    assert_posting_as_lucy(log=print)
    client = smp._client()
    channel = a.channel or client.conversations_open(users=",".join(users))["channel"]["id"]
    if path:
        extra = {}
        st = snippet_type(path)
        if st:
            extra["snippet_type"] = st
        r = client.files_upload_v2(channel=channel, file=str(path), filename=path.name, initial_comment=text, **extra)
        print("✓ sent %s as Lucy to %s" % (path.name, channel))
        return 0
    r = client.chat_postMessage(channel=channel, text=text, unfurl_links=False, unfurl_media=False)
    print("✓ sent as Lucy to %s (ts %s)" % (channel, r.get("ts")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
