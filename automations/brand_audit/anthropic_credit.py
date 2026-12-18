"""Spend the free monthly API credit from Claude plans before the paid balance.

Some Claude plans (Max, Team) come with API credit each month, but only in an
API account of their own, never in the "Alphalete Marketing" one the Lucys pay
into. Megan, 2026-12-18: "link the unused API credits to the lucys". So each
of those accounts gets a key, listed in keys.json as `anthropic_credit_keys`,
and every Claude call tries those keys first:

  - credit left           -> the call is answered on the free credit
  - credit used up        -> Anthropic answers 400 "credit balance is too low";
                             that key is skipped for a day, the call goes on
                             with the next key, and finally the main key
  - rate limited (429) or the key no longer works (401/403)
                          -> this one call goes on with the next key (credit
                             accounts start on the lowest rate limits)

Any other answer (a real result, or an error the main key would give too) is
returned as is, so a report sees exactly what it saw before. With no credit
keys listed, nothing here runs at all.

The "skip for a day" list lives in ~/.config/brand-audit/credit-keys-spent.json
on each machine. A day later the key is tried once more, which is how a new
month's credit gets picked up whatever day the plan renews on.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

SPENT_PATH = Path.home() / ".config" / "brand-audit" / "credit-keys-spent.json"
RETRY_AFTER_S = 24 * 3600
_NEXT_KEY_STATUSES = (401, 403, 429)


def _fp(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def _spent() -> dict:
    try:
        return json.loads(SPENT_PATH.read_text())
    except Exception:
        return {}


def _mark_spent(key: str) -> None:
    data = _spent()
    data[_fp(key)] = time.time() + RETRY_AFTER_S
    try:
        SPENT_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = SPENT_PATH.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, SPENT_PATH)
    except Exception as e:  # never fail a report over the skip list
        log.warning("couldn't save credit-keys-spent.json: %s", e)


def live_keys(keys) -> list:
    now = time.time()
    spent = _spent()
    return [k for k in keys if float(spent.get(_fp(k), 0)) <= now]


def _credit_used_up(resp: httpx.Response) -> bool:
    return resp.status_code == 400 and "credit balance" in resp.text.lower()


class CreditFirstTransport(httpx.BaseTransport):
    """Sends Messages calls on the credit keys first, then the main key."""

    def __init__(self, credit_keys, inner: httpx.BaseTransport | None = None):
        self._keys = [k for k in credit_keys if k]
        self._inner = inner or httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if request.method != "POST" or not request.url.path.startswith("/v1/messages"):
            return self._inner.handle_request(request)
        body = request.read()
        for key in live_keys(self._keys):
            headers = request.headers.copy()
            headers["x-api-key"] = key
            attempt = httpx.Request(request.method, request.url, headers=headers,
                                    content=body, extensions=request.extensions)
            resp = self._inner.handle_request(attempt)
            if resp.status_code < 400:
                return resp
            resp.read()
            if _credit_used_up(resp):
                log.info("credit key %s used up; skipping it for a day", _fp(key))
                _mark_spent(key)
                continue
            if resp.status_code in _NEXT_KEY_STATUSES:
                continue
            return resp
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()
