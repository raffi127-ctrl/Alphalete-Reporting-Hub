"""Thin client for the Blue Ink eSignature API v2.

Deliberately plain `requests` rather than the official blueink-client-python
SDK: Lucy 2 runs python 3.9 and every report here has to run on macOS AND
Windows, so one less pinned dependency is one less thing to break on a runner.

Docs: https://developer.blueink.com/api/  (base https://api.blueink.com/api/v2,
auth header `Authorization: Token <private key>`).
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

try:
    import requests
except ModuleNotFoundError:     # an office machine: see _urllib_request below
    requests = None

from automations.blueink_docs import config

TIMEOUT = 60

# Bundle status codes, per the API spec's enum.
BUNDLE_STATUS = {
    "ne": "new", "dr": "draft", "pr": "processing", "pe": "pending",
    "se": "sent", "st": "started", "de": "declined", "ca": "cancelled",
    "ex": "expired", "fa": "failed", "co": "complete",
}
# Packet (per-signer) status codes.
PACKET_STATUS = {
    "ne": "new", "re": "ready", "pe": "pending", "se": "sent",
    "st": "started", "co": "complete", "ca": "cancelled", "ex": "expired",
    "fa": "failed", "de": "declined", "ra": "reassigned",
}


class BlueInkError(RuntimeError):
    pass


@dataclass
class SentBundle:
    bundle_id: str
    status: str          # human-readable, e.g. "sent"
    label: str


def _headers() -> dict:
    return {"Authorization": f"Token {config.api_key()}",
            "Content-Type": "application/json"}


# A read timeout on one bundle used to kill a whole run: the new-starts button
# fetches ~20 packets in a row, and Blue Ink drops one often enough that the
# build failed three times running with nothing to show for it (2026-09-10).
# A timeout is not an answer, so ask again rather than treating it as one.
RETRIES = 3
RETRY_WAIT = 3          # seconds, doubled each time


class _Resp:
    """The four things this module reads off a response, and nothing else."""

    def __init__(self, status_code: int, content: bytes):
        self.status_code = status_code
        self.content = content

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", "replace")

    def json(self):
        import json as _json
        return _json.loads(self.content.decode("utf-8"))


def _urllib_request(method: str, url: str, headers: dict, timeout: float,
                    json=None, params=None) -> "_Resp":
    """`requests.request` for a machine that has not got requests.

    WHY THIS EXISTS. Blue Ink is reached over plain HTTPS with a token header,
    and `requests` is the only thing in this module that is not in the
    standard library -- but nothing installs Python packages on an office
    machine: there is no pip step in install.sh or update.sh and the agent
    declares no dependencies. So the Blue Ink step failed on Raf's box with
    "No module named 'requests'" the moment it was asked to run there
    (2026-12-01), and would on all forty-four.

    ONLY WHAT THIS MODULE ACTUALLY SENDS: a JSON body or a query string, and
    the four fields `_request` reads back. An HTTPError IS an answer -- Blue
    Ink says 401 and 429 that way and the caller turns both into something an
    owner can act on -- so it is handed back as a response rather than raised.
    """
    import json as _json
    import urllib.error
    import urllib.parse
    import urllib.request
    if params:
        url = "%s?%s" % (url, urllib.parse.urlencode(params))
    body = _json.dumps(json).encode("utf-8") if json is not None else None
    req = urllib.request.Request(url, data=body, headers=dict(headers),
                                 method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as got:
            return _Resp(got.status, got.read())
    except urllib.error.HTTPError as err:
        return _Resp(err.code, err.read() or b"")


def _request(method: str, path: str, **kw):
    url = f"{config.API_BASE}{path}"
    wait = RETRY_WAIT
    # A TIMEOUT IS NOT AN ANSWER whichever library asked. The two branches
    # raise their own classes for it, so the tuple is built rather than named.
    import socket
    import urllib.error
    slow = (socket.timeout, urllib.error.URLError, TimeoutError, OSError)
    if requests is not None:
        slow = (requests.exceptions.Timeout,
                requests.exceptions.ConnectionError)
    for attempt in range(RETRIES):
        try:
            if requests is not None:
                resp = requests.request(method, url, headers=_headers(),
                                        timeout=TIMEOUT, **kw)
            else:
                resp = _urllib_request(method, url, _headers(), TIMEOUT, **kw)
            break
        except slow as err:
            if attempt == RETRIES - 1:
                raise BlueInkError(
                    f"{method} {path}: Blue Ink did not answer after "
                    f"{RETRIES} tries ({err.__class__.__name__}).") from None
            time.sleep(wait)
            wait *= 2
    if resp.status_code == 401:
        raise BlueInkError(
            "Blue Ink rejected the API key (401). Check blueink-creds.json "
            "holds the PRIVATE key from the alphaletemarketing@gmail.com "
            "account, not a public/publishable one.")
    if resp.status_code == 429:
        raise BlueInkError("Blue Ink rate limit hit (429) -- back off and rerun.")
    if not resp.ok:
        raise BlueInkError(f"{method} {path} -> {resp.status_code}: {resp.text[:400]}")
    if resp.status_code == 204 or not resp.content:
        return None
    return resp.json()


def _results(payload):
    """The list endpoints return either a bare array or a paginated object."""
    if isinstance(payload, dict):
        return payload.get("results") or payload.get("data") or []
    return payload or []


def list_envelope_templates() -> list:
    """Every enabled envelope template on the account, newest first."""
    return _results(_request("GET", "/envelope-templates/",
                             params={"page": 1, "per_page": 50}))


def send_from_template(name: str, email: str, phone: str = "",
                       template_id_: Optional[str] = None,
                       label: Optional[str] = None,
                       is_test: bool = False) -> SentBundle:
    """Create -- and thereby SEND -- one bundle to one signer.

    Creating a bundle launches it immediately; there is no separate send step
    and no undo, which is why every caller is gated behind --send.
    """
    packet = {"key": config.SIGNER_KEY, "name": name, "email": email,
              "deliver_via": "email"}
    if phone:
        packet["phone"] = phone
    body = {
        "label": label or f"{config.BUNDLE_LABEL} - {name}",
        "email_subject": config.EMAIL_SUBJECT,
        "email_message": config.EMAIL_MESSAGE,
        "is_test": is_test,
        "packets": [packet],
        "envelope_template": {"template_id": template_id_ or config.template_id()},
    }
    data = _request("POST", "/bundles/create_from_envelope_template/", json=body) or {}
    raw = str(data.get("status", ""))
    return SentBundle(bundle_id=str(data.get("id", "")),
                      status=BUNDLE_STATUS.get(raw, raw or "unknown"),
                      label=str(data.get("label", "")))


# THE REMIND CALL LIVES ON THE PACKET, NOT THE BUNDLE (probed 2026-11-20).
#   OPTIONS /bundles/<id>/remind/            -> 404, no such route
#   OPTIONS /packets/<key>/remind/           -> 200, allow='PUT, OPTIONS'
# Confirmed meaningful by checking OPTIONS against routes that do exist
# (/bundles/ answers 200 with an Allow header), so the 404 is an absence and
# not an unsupported method.
#
# THIS IS WHY THE CHASES ARE SAFE. Our client could only ever CREATE a bundle,
# and creating one launches it -- so "they have not signed yet" would have
# meant sending a second contract packet, the exact thing the double-send
# guard exists to stop. A remind re-sends the invitation for the packet that
# is already out: same bundle, same link, nothing duplicated.
PACKET_REMIND = "/packets/%s/remind/"


def remind_packet(packet_id: str) -> None:
    """Re-send one signer's invitation. No new bundle, no second contract.

    TAKES THE PACKET'S `id`, NOT ITS `key`. A packet carries both: `key` is
    the template's role label ("employee-1" on every bundle from the same
    template), `id` is this packet's own ("pEBs3Kgr2g"). The route resolves
    the id alone -- by key it answers 404 "No Packet matches the given
    query", proved live on 2026-11-20.
    """
    if not str(packet_id or "").strip():
        raise BlueInkError("remind_packet needs a packet id")
    _request("PUT", PACKET_REMIND % packet_id)


def packets_of(bundle_id: str) -> list:
    """The signer packets on a bundle, each with its own status and key.

    `?include=packets` is REFUSED -- the API answers 400 and names what it
    will take ("events, files, data") -- but the bundle detail carries the
    packets anyway, so ask for the bundle plainly.
    """
    data = _request("GET", f"/bundles/{bundle_id}/") or {}
    return list(data.get("packets") or [])


def unsigned_packets(bundle_id: str) -> list:
    """Only the packets still owed a signature.

    A reminder to somebody who has already signed is the one thing a chase
    must never do, so the filter is on what the packet SAYS it is rather than
    on the bundle's overall state: a bundle reads "started" the moment one of
    several signers is done.
    """
    done = ("complete", "cancelled", "expired", "failed", "declined")
    out = []
    for p in packets_of(bundle_id):
        said = PACKET_STATUS.get(str(p.get("status", "")), str(p.get("status", "")))
        if said not in done:
            out.append(p)
    return out


def bundle_status(bundle_id: str) -> str:
    """Human-readable status for one bundle ('sent', 'complete', ...)."""
    data = _request("GET", f"/bundles/{bundle_id}/") or {}
    raw = str(data.get("status", ""))
    return BUNDLE_STATUS.get(raw, raw or "unknown")
