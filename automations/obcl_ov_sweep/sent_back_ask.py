"""A rejected owner submit goes to the people who can fix it.

Megan 2026-12-31, on Myrathal Hernandez (headshot sent back for headwear): it
belongs in Raf's recruiting channel, tagging Alisson, with the reason for the
rejection. Same shape as charter_uploads/id_ask: one line in the channel, the
reason in the thread. Alerts to Megan and Eve stay for real breakdowns --
including this post not going out.

THE CHANNEL IS THE RECORD, not a file: Alphalete's OBCL sweep and raf's board
run on different Lucys and can both meet the same person. The same person sent
back for a DIFFERENT reason is a new post.
"""
from __future__ import annotations

import re
import time

from automations.obcl_ov_sweep.owner_submit import SENT_BACK_MARK, SENT_BACK_PHOTOS
from automations.shared.new_start_steps import SLACK_CHANNEL_ID as CHANNEL

ALISSON = "U0BBG374GE9"
LOOK_BACK_DAYS = 14
PHOTO_LINE = "This is the photo we submitted:"
OFFICES = ("", "raf", "alphalete")      # whose new starts this channel handles


def reason_of(detail: str):
    """The rejection reason in a submit_one refusal, "" when it was sent back
    without one we could read, None when it was not sent back at all."""
    _, mark, why = str(detail or "").partition(SENT_BACK_MARK)
    return why.strip() if mark else None


def header(name: str) -> str:
    return f"Owner submit rejected: {name} <@{ALISSON}>"


def reply(why: str) -> str:
    said = (f"Reason: {why}" if why else
            "OwnerVille didn't show a reason Lucy could read.")
    return (f"{said}\n\nPlease fix it in OwnerVille, then check the "
            f"\"Resubmit\" box under Owner Submit and save.")


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _already(cli, name: str, why: str) -> bool:
    oldest = str(time.time() - LOOK_BACK_DAYS * 86400)
    cursor = None
    while True:
        kw = {"cursor": cursor} if cursor else {}
        got = cli.conversations_history(channel=CHANNEL, oldest=oldest,
                                        limit=200, **kw)
        for m in got.get("messages") or []:
            if _norm(m.get("text")) != _norm(header(name)):
                continue
            thread = cli.conversations_replies(channel=CHANNEL, ts=m["ts"],
                                               limit=50).get("messages") or []
            if any(_norm(reply(why)) == _norm(r.get("text")) for r in thread):
                return True
        cursor = (got.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            return False


def ask(name: str, why: str, *, photo=None, client=None, log=print) -> bool:
    """Post it once. True when recruiting has it (now or from before)."""
    try:
        if client is None:
            from automations.shared import slack_metrics_post as smp
            client = smp._client()
        if _already(client, name, why):
            return True
        ts = client.chat_postMessage(channel=CHANNEL, text=header(name))["ts"]
        client.chat_postMessage(channel=CHANNEL, thread_ts=ts, text=reply(why))
    except Exception as e:                                  # noqa: BLE001
        log(f"  {name}: rejection NOT fully posted to recruiting "
            f"({type(e).__name__}: {str(e)[:120]})")
        return False
    if photo:
        # Last, and never a reason to call the post failed: the reason is up.
        try:
            client.files_upload_v2(channel=CHANNEL, thread_ts=ts,
                                   file=str(photo), title=f"{name} - submitted photo",
                                   initial_comment=PHOTO_LINE)
        except Exception as e:                              # noqa: BLE001
            log(f"  {name}: posted, but the photo did not attach "
                f"({type(e).__name__}: {str(e)[:120]})")
    log(f"  {name}: rejection posted to recruiting ({ts})")
    return True


def hand_over(failures, office_key: str = "", *, client=None, log=print) -> list:
    """Post the sent-back ones to recruiting; return what is left for the
    corrections channel. Another office's people are never posted here."""
    if str(office_key or "").strip().lower() not in OFFICES:
        return list(failures)
    left = []
    for name, why in failures:
        reason = reason_of(why)
        if reason is None or not ask(
                name, reason, photo=SENT_BACK_PHOTOS.get(name), client=client,
                log=log):
            left.append((name, why))
    return left
