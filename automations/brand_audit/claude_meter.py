"""Which automation spends what on Claude — measured, not guessed.

Every automation shares one API key, so the Claude Console can only show the
total. Megan, 2026-12-18: "rank the automations by what they cost". Every call
goes through credentials.anthropic_client(), so this meter sits there and, for
each answered Messages call, writes one line to

    output/logs/claude-usage-YYYY-MM.jsonl
        {"ts", "job", "model", "in", "out", "cache_read", "cache_write", "acct", "usd"}

  job   the automation file that made the call, e.g. first_round_scorecards/grade
  acct  "credit" (a plan's free monthly credit paid), "main" (the paid account)
        "batch" / "credit-batch" (one request of a half-price batch, on the
        paid account / on free credit, counted when its results are read)
  usd   price of the call (half for "batch"); on "credit" calls we didn't pay it

and rewrites output/logs/claude-usage-summary.log — this month so far, most
expensive first — which `lucy logtail claude-usage-summary "" 60` reads from
the laptop. The meter only ever reads and logs: a fault in it is swallowed, so
it can never fail or change a report's Claude call.
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

import httpx

from automations.brand_audit.config import REPO_ROOT

LOG_DIR = REPO_ROOT / "output" / "logs"
SUMMARY = LOG_DIR / "claude-usage-summary.log"
_MAX_BODY = 50 * 1024 * 1024
_BATCH_ACCTS = ("batch", "credit-batch")
_FREE_ACCTS = ("credit", "credit-batch")

# $ per million tokens (input, output). Longest prefix wins.
PRICES = {
    "claude-fable-5-2": (8, 40), "claude-mythos-5-2": (8, 40),
    "claude-fable-5": (10, 50), "claude-mythos-5": (10, 50),
    "claude-opus-5-5": (4, 20), "claude-opus-5": (5, 25), "claude-opus-4": (5, 25),
    "claude-sonnet-5": (2, 10), "claude-sonnet-4": (3, 15),
    "claude-haiku-5-5": (0.10, 0.50), "claude-haiku-4": (1, 5),
}
_SKIP_FILES = ("brand_audit/claude_meter.py", "brand_audit/anthropic_credit.py",
               "brand_audit/credentials.py")


def price(model: str) -> tuple:
    best = max((p for p in PRICES if (model or "").startswith(p)), key=len, default=None)
    return PRICES[best] if best else (5, 25)


def cost(model, inp, out, cache_read=0, cache_write=0) -> float:
    pi, po = price(model)
    return (inp * pi + cache_write * pi * 1.25 + cache_read * pi * 0.1 + out * po) / 1e6


def job_name() -> str:
    """The automation file that asked for this call: the innermost frame under
    automations/ that isn't this plumbing."""
    root = str(REPO_ROOT / "automations") + os.sep
    f = sys._getframe(1)
    while f is not None:
        fn = f.f_code.co_filename
        if fn.startswith(root):
            rel = fn[len(root):].replace(os.sep, "/")
            if not rel.endswith(_SKIP_FILES):
                return rel[:-3] if rel.endswith(".py") else rel
        f = f.f_back
    main = getattr(sys.modules.get("__main__"), "__file__", "") or (sys.argv[0] if sys.argv else "")
    return Path(main).stem or "unknown"


def _usage(body: bytes, content_type: str) -> tuple:
    """(model, usage dict) from a JSON or streamed (SSE) Messages answer."""
    text = body.decode("utf-8", "replace")
    if "event-stream" not in content_type:
        d = json.loads(text)
        return d.get("model", ""), d.get("usage") or {}
    model, usage = "", {}
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        try:
            ev = json.loads(line[5:].strip())
        except ValueError:
            continue
        if ev.get("type") == "message_start":
            msg = ev.get("message") or {}
            model = msg.get("model", model)
            usage.update({k: v for k, v in (msg.get("usage") or {}).items() if v is not None})
        elif ev.get("type") == "message_delta":
            usage.update({k: v for k, v in (ev.get("usage") or {}).items() if v is not None})
    return model, usage


def _decode(raw: bytes, encoding: str) -> bytes:
    """Undo gzip/deflate/br/zstd the way httpx itself does (it only asks for
    what it can decode, so whatever came back, it can undo)."""
    if not encoding:
        return raw
    return httpx.Response(200, headers={"content-encoding": encoding}, content=raw).read()


def _batch_results(body: bytes) -> list:
    """[(model, usage)] for each answered request in a batch's results (JSONL)."""
    out = []
    for line in body.decode("utf-8", "replace").splitlines():
        try:
            r = json.loads(line).get("result") or {}
        except ValueError:
            continue
        msg = r.get("message") or {}
        if r.get("type") == "succeeded" and msg.get("usage"):
            out.append((msg.get("model", ""), msg["usage"]))
    return out


def record(job: str, acct: str, model: str, usage: dict, now: float | None = None) -> None:
    now = now or time.time()
    row = {
        "ts": int(now), "job": job, "model": model, "acct": acct,
        "in": int(usage.get("input_tokens") or 0),
        "out": int(usage.get("output_tokens") or 0),
        "cache_read": int(usage.get("cache_read_input_tokens") or 0),
        "cache_write": int(usage.get("cache_creation_input_tokens") or 0),
    }
    usd = cost(model, row["in"], row["out"], row["cache_read"], row["cache_write"])
    row["usd"] = round(usd / 2 if acct in _BATCH_ACCTS else usd, 6)    # batches bill at half price
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"claude-usage-{time.strftime('%Y-%m', time.localtime(now))}.jsonl"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
    _write_summary(path)


def summary_lines(path: Path) -> list:
    by_job = defaultdict(lambda: [0, 0.0, 0.0])          # calls, usd, usd on credit
    first = last = None
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        s = by_job[r["job"]]
        s[0] += 1
        s[1] += r["usd"]
        s[2] += r["usd"] if r.get("acct") in _FREE_ACCTS else 0
        first = r["ts"] if first is None else min(first, r["ts"])
        last = r["ts"] if last is None else max(last, r["ts"])
    if not by_job:
        return []
    total = sum(s[1] for s in by_job.values())
    free = sum(s[2] for s in by_job.values())
    span = f"{time.strftime('%m/%d', time.localtime(first))}-{time.strftime('%m/%d %H:%M', time.localtime(last))}"
    out = [f"{span} ${total:.2f} total, ${free:.2f} of it on free credit"]
    for job, (n, usd, _) in sorted(by_job.items(), key=lambda kv: -kv[1][1]):
        out.append(f"${usd:.2f} {job} ({n})")
    return out


def _write_summary(path: Path) -> None:
    # Re-reading the month on every call adds up, so refresh at most once a minute.
    try:
        if time.time() - SUMMARY.stat().st_mtime < 60:
            return
    except OSError:
        pass
    tmp = SUMMARY.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text("\n".join(summary_lines(path)) + "\n", encoding="utf-8")
    os.replace(tmp, SUMMARY)


class _MeteredStream(httpx.SyncByteStream):
    def __init__(self, inner, job, acct, content_type, encoding):
        self._inner, self._job, self._acct = inner, job, acct
        self._ctype, self._enc = content_type, encoding
        self._buf, self._size, self._done = [], 0, False

    def __iter__(self):
        for chunk in self._inner:
            if self._size < _MAX_BODY:
                self._buf.append(chunk)
                self._size += len(chunk)
            yield chunk

    def close(self):
        try:
            self._inner.close()
        finally:
            if not self._done:
                self._done = True
                try:
                    if self._size < _MAX_BODY:
                        body = _decode(b"".join(self._buf), self._enc)
                        if self._acct in _BATCH_ACCTS:
                            for model, usage in _batch_results(body):
                                record(self._job, self._acct, model, usage)
                        else:
                            model, usage = _usage(body, self._ctype)
                            if usage:
                                record(self._job, self._acct, model, usage)
                except Exception:  # noqa: BLE001 — the meter never breaks a call
                    pass


def metered(resp: httpx.Response, job: str, acct: str) -> httpx.Response:
    """The same answer, with its body counted as it streams past."""
    try:
        stream = _MeteredStream(resp.stream, job, acct, resp.headers.get("content-type", ""),
                                resp.headers.get("content-encoding", ""))
        return httpx.Response(resp.status_code, headers=resp.headers, stream=stream,
                              extensions=resp.extensions)
    except Exception:  # noqa: BLE001
        return resp


if __name__ == "__main__":
    month = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y-%m")
    p = LOG_DIR / f"claude-usage-{month}.jsonl"
    print("\n".join(summary_lines(p)) if p.exists() else f"no Claude usage logged for {month} yet")
