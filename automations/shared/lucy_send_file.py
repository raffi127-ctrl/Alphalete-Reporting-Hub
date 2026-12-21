"""Lucy sends a file to people on Slack, as herself.

A file made on another machine (a PDF Claude built on the mini, say) can't reach
Lucy's Slack login, which lives only on the Lucy box. So it goes over in a
private Sheet tab instead:

  sender:  drop(path, comment)          -> base64 into the 'file drop' tab
  Lucy:    lucy rerun lucy_send_file --to U046G04P5LG,U05LLCCSB2Q
           -> reads the tab, posts the file as Lucy to a DM with those people,
              then clears the tab so nothing is left behind.

Tab layout ('file drop' in the logdump workbook): A1 file name, B1 the comment
posted with it, A2.. the file's base64 in chunks (a cell holds 50,000 chars).
"""
from __future__ import annotations

import argparse
import base64
import sys
import tempfile
from pathlib import Path
from typing import List, Sequence, Tuple

WORKBOOK = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"
TAB = "file drop"
CHUNK = 45000
MAX_BYTES = 2_000_000


def to_rows(name: str, comment: str, data: bytes) -> List[List[str]]:
    b64 = base64.b64encode(data).decode("ascii")
    return [[name, comment]] + [[b64[i:i + CHUNK]] for i in range(0, len(b64), CHUNK)]


def from_rows(rows: Sequence[Sequence[str]]) -> Tuple[str, str, bytes]:
    if not rows or not rows[0] or not rows[0][0].strip():
        raise SystemExit("the '%s' tab is empty: nothing to send" % TAB)
    name = rows[0][0].strip()
    comment = rows[0][1] if len(rows[0]) > 1 else ""
    b64 = "".join((r[0] if r else "").strip() for r in rows[1:])
    if not b64:
        raise SystemExit("the '%s' tab names %s but holds no file data" % (TAB, name))
    return name, comment, base64.b64decode(b64)


def _tab():
    from automations.recruiting_report.fill import _retry, open_by_key
    wb = _retry(lambda: open_by_key(WORKBOOK))
    try:
        return wb.worksheet(TAB)
    except Exception:  # noqa: BLE001 - gspread WorksheetNotFound
        return wb.add_worksheet(title=TAB, rows=60, cols=2)


def drop(path: str, comment: str = "") -> int:
    """Sender side: put the file in the tab. Returns the number of chunks."""
    data = Path(path).read_bytes()
    if len(data) > MAX_BYTES:
        raise SystemExit("%s is %d bytes; the drop tab takes up to %d" % (path, len(data), MAX_BYTES))
    rows = to_rows(Path(path).name, comment, data)
    ws = _tab()
    ws.clear()
    if ws.row_count < len(rows):
        ws.add_rows(len(rows) - ws.row_count)
    ws.update(values=rows, range_name="A1", value_input_option="RAW")
    return len(rows) - 1


def send(to: Sequence[str], log=print) -> int:
    from automations.icd_alerts.post import assert_posting_as_lucy
    from automations.shared import slack_metrics_post as smp
    ws = _tab()
    name, comment, data = from_rows(ws.get_all_values())
    assert_posting_as_lucy(log=log)
    client = smp._client()
    ch = client.conversations_open(users=",".join(to))["channel"]["id"]
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / name
        p.write_bytes(data)
        client.files_upload_v2(channel=ch, file=str(p), filename=name,
                               title=Path(name).stem, initial_comment=comment or None)
    ws.clear()
    log("✓ posted %s (%d bytes) as Lucy to %s; drop tab cleared" % (name, len(data), ch))
    print("=== done ===", flush=True)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="lucy_send_file", description=__doc__.split("\n")[0])
    ap.add_argument("--to", required=True, help="Slack user ids, comma-separated")
    a = ap.parse_args(argv)
    to = [u.strip() for u in a.to.split(",") if u.strip()]
    return send(to)


if __name__ == "__main__":
    sys.exit(main())
