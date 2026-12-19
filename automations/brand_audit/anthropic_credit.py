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

Every answered call is also counted per automation (claude_meter.py). Any
other answer (a real result, or an error the main key would give too) is
returned as is, so a report sees exactly what it saw before. With no credit
keys listed, nothing here runs at all.

Batches (the 1st round graders send their interviews as one half-price
batch) use the credit too, but a batch only exists in the account that made
it. So the key each batch was sent on is remembered in
~/.config/brand-audit/credit-batches.json, and every later call about that
batch (status, results, cancel) goes on that same key, even after its credit
is used up (reading costs nothing). A batch the credit keys can't take goes
on the main key, exactly as before.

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
_SINGLE_CALLS = ("/v1/messages", "/v1/messages/count_tokens")
_BATCHES = "/v1/messages/batches"
BATCHES_PATH = Path.home() / ".config" / "brand-audit" / "credit-batches.json"
KEEP_BATCH_S = 30 * 24 * 3600     # a batch's results stay readable for 29 days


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


def _batch_keys() -> dict:
    try:
        return json.loads(BATCHES_PATH.read_text())
    except Exception:
        return {}


def _remember_batch(batch_id: str, key: str) -> bool:
    now = time.time()
    data = {k: v for k, v in _batch_keys().items()
            if now - float(v.get("ts", 0)) < KEEP_BATCH_S}
    data[batch_id] = {"fp": _fp(key), "ts": now}
    try:
        BATCHES_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = BATCHES_PATH.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, BATCHES_PATH)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("couldn't save credit-batches.json: %s", e)
        return False


def _job():
    """Which automation is calling (claude_meter.py); never fails the call."""
    try:
        from automations.brand_audit.claude_meter import job_name
        return job_name()
    except Exception:  # noqa: BLE001
        return None


def _metered(resp, job, acct):
    if job is None:
        return resp
    try:
        from automations.brand_audit.claude_meter import metered
        return metered(resp, job, acct)
    except Exception:  # noqa: BLE001
        return resp


def _credit_used_up(resp: httpx.Response) -> bool:
    return resp.status_code == 400 and "credit balance" in resp.text.lower()


class CreditFirstTransport(httpx.BaseTransport):
    """Sends Messages calls and new batches on the credit keys first, then the
    main key; everything about an existing batch goes on the key that made it."""

    def __init__(self, credit_keys, inner: httpx.BaseTransport | None = None):
        self._keys = [k for k in credit_keys if k]
        self._inner = inner or httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.rstrip("/")
        if request.method == "POST" and path in _SINGLE_CALLS:
            return self._single(request, path)
        if request.method == "POST" and path == _BATCHES:
            return self._new_batch(request)
        if path.startswith(_BATCHES + "/"):
            return self._existing_batch(request, path)
        return self._inner.handle_request(request)

    def _send(self, request: httpx.Request, key: str, body: bytes) -> httpx.Response:
        headers = request.headers.copy()
        headers["x-api-key"] = key
        return self._inner.handle_request(httpx.Request(
            request.method, request.url, headers=headers, content=body,
            extensions=request.extensions))

    def _single(self, request: httpx.Request, path: str) -> httpx.Response:
        job = None if path.endswith("/count_tokens") else _job()
        body = request.read()
        for key in live_keys(self._keys):
            resp = self._send(request, key, body)
            if resp.status_code < 400:
                return _metered(resp, job, "credit")
            resp.read()
            if _credit_used_up(resp):
                log.info("credit key %s used up; skipping it for a day", _fp(key))
                _mark_spent(key)
                continue
            if resp.status_code in _NEXT_KEY_STATUSES:
                continue
            return resp
        resp = self._inner.handle_request(request)
        return _metered(resp, job, "main") if resp.status_code < 400 else resp

    def _new_batch(self, request: httpx.Request) -> httpx.Response:
        """Any refusal from a credit account moves on (the main key is known to
        take batches), so a batch is never lost over a credit account."""
        body = request.read()
        for key in live_keys(self._keys):
            resp = self._send(request, key, body)
            resp.read()
            if resp.status_code < 400:
                try:
                    batch_id = resp.json()["id"]
                except Exception:  # noqa: BLE001
                    batch_id = None
                if batch_id and _remember_batch(batch_id, key):
                    return resp
                # Made on the credit account but not written down, so nothing
                # could read it back: cancel it there and use the main key.
                log.warning("credit batch %s not remembered; cancelled, using the main key", batch_id)
                if batch_id:
                    self._cancel(request, key, batch_id)
                break
            if _credit_used_up(resp):
                log.info("credit key %s used up; skipping it for a day", _fp(key))
                _mark_spent(key)
        return self._inner.handle_request(request)

    def _cancel(self, request: httpx.Request, key: str, batch_id: str) -> None:
        headers = {k: v for k, v in request.headers.items()
                   if k.lower() not in ("content-length", "content-type")}
        try:
            self._send(httpx.Request("POST", request.url.copy_with(
                path=f"{_BATCHES}/{batch_id}/cancel"), headers=headers), key, b"")
        except Exception:  # noqa: BLE001
            pass

    def _existing_batch(self, request: httpx.Request, path: str) -> httpx.Response:
        batch_id = path[len(_BATCHES) + 1:].split("/", 1)[0]
        fp = (_batch_keys().get(batch_id) or {}).get("fp")
        key = next((k for k in self._keys if _fp(k) == fp), None) if fp else None
        resp = (self._send(request, key, request.read()) if key
                else self._inner.handle_request(request))
        if request.method == "GET" and path.endswith("/results") and resp.status_code == 200:
            return _metered(resp, _job(), "credit-batch" if key else "batch")
        return resp

    def close(self) -> None:
        self._inner.close()
