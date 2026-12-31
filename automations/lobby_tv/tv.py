"""Talk to the lobby's Samsung TV over the office Wi-Fi: find it, wake it, hand it
a video, turn it off. Standard library plus tornado (already in every venv).

ONE TV ONLY. "Office 2" is the same model as the lobby TV, so a name or a model is
never enough: every command goes to the TV whose id was pinned with `--pair`.
"""
from __future__ import annotations

import base64
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.request
from typing import Dict, List, Optional
from urllib.parse import urljoin
from xml.sax.saxutils import escape, unescape

RENDERER = "urn:schemas-upnp-org:device:MediaRenderer:1"
AVT = "urn:schemas-upnp-org:service:AVTransport:1"
REMOTE = "Lucy"          # the name the TV shows when it asks to allow her
INFO_PORT, REMOTE_PORT = 8001, 8002


def search(seconds: float = 4) -> List[str]:
    """Where every screen that plays sent videos describes itself. Asks, plays nothing."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0.5)
    ask = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
           f'MAN: "ssdp:discover"\r\nMX: 2\r\nST: {RENDERER}\r\n\r\n').encode()
    found, end, again = [], time.time() + seconds, 0.0
    try:
        while time.time() < end:
            if time.time() >= again:
                s.sendto(ask, ("239.255.255.250", 1900))
                again = time.time() + 1.5
            try:
                hit = re.search(r"(?im)^location:\s*(\S+)", s.recv(4096).decode("latin1"))
            except socket.timeout:
                continue
            if hit and hit.group(1) not in found:
                found.append(hit.group(1))
    finally:
        s.close()
    return found


def describe(url: str) -> Optional[Dict[str, str]]:
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            x = r.read().decode("utf-8", "ignore")
    except OSError:
        return None

    def tag(name: str, text: str = x) -> str:
        m = re.search(rf"<{name}>([^<]*)</{name}>", text)
        return unescape(m.group(1).strip()) if m else ""
    service = next((b for b in re.findall(r"<service>.*?</service>", x, re.S) if AVT in b), "")
    if not service or not tag("UDN"):
        return None
    return {"id": tag("UDN"), "name": tag("friendlyName"), "model": tag("modelName"),
            "url": url, "ip": url.split("//", 1)[1].split(":")[0].split("/")[0],
            "control": urljoin(url, tag("controlURL", service))}


def find_all() -> List[Dict[str, str]]:
    return [d for d in (describe(u) for u in search()) if d]


def info(ip: str) -> dict:
    """Samsung's own facts (name, on/standby, Wi-Fi address). {} = not answering."""
    try:
        with urllib.request.urlopen(f"http://{ip}:{INFO_PORT}/api/v2/", timeout=4) as r:
            return json.loads(r.read().decode("utf-8")).get("device", {})
    except (OSError, ValueError):
        return {}


def wake(mac: str) -> None:
    """Works only with 'Power On with Mobile' switched on in the TV's settings."""
    raw = bytes.fromhex(re.sub(r"[^0-9a-fA-F]", "", mac or ""))
    if len(raw) != 6:
        return
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for _ in range(3):
            s.sendto(b"\xff" * 6 + raw * 16, ("255.255.255.255", 9))


def my_ip(tv_ip: str) -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((tv_ip, 9))
        return s.getsockname()[0]


class Refused(OSError):
    """The TV answered, and the answer was no."""


def call(tv: Dict[str, str], action: str, **args: str) -> Dict[str, str]:
    """One playback command. Raises Refused when the TV says no, OSError when it isn't there."""
    body = "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in args.items())
    xml = ('<?xml version="1.0" encoding="utf-8"?>'
           '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
           's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
           f'<u:{action} xmlns:u="{AVT}"><InstanceID>0</InstanceID>{body}</u:{action}>'
           '</s:Body></s:Envelope>')
    req = urllib.request.Request(tv["control"], xml.encode("utf-8"), {
        "Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": f'"{AVT}#{action}"'})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            text = r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        try:
            said = e.read().decode("utf-8", "ignore")
        except OSError:
            said = ""
        why = re.findall(r"<error(?:Code|Description)>([^<]*)<", said)
        raise Refused(f"{action}: {' '.join(why) or f'HTTP {e.code}'}") from None
    return {k: unescape(v) for k, v in re.findall(r"<(\w+)>([^<]*)</\1>", text)}


FLAGS = "DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000"


def _card(url: str, title: str, size: int) -> str:
    return ('<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
            '<item id="1" parentID="0" restricted="1">'
            f'<dc:title>{escape(title)}</dc:title><upnp:class>object.item.videoItem</upnp:class>'
            f'<res protocolInfo="http-get:*:video/mp4:{FLAGS}" size="{size}">{escape(url)}</res>'
            '</item></DIDL-Lite>')


def play(tv, url: str, title: str, size: int) -> None:
    call(tv, "SetAVTransportURI", CurrentURI=url, CurrentURIMetaData=_card(url, title, size))
    call(tv, "Play", Speed="1")


def line_up(tv, url: str, title: str, size: int) -> None:
    """The video the TV moves on to by itself, so there's no menu between two."""
    call(tv, "SetNextAVTransportURI", NextURI=url, NextURIMetaData=_card(url, title, size))


def now(tv) -> Dict[str, str]:
    state = call(tv, "GetTransportInfo").get("CurrentTransportState", "")
    where = call(tv, "GetPositionInfo")
    return {"state": state, "url": where.get("TrackURI", ""), "at": where.get("RelTime", "")}


def remote(ip: str, token: str = "", key: str = "", wait: float = 45, hold: float = 0) -> str:
    """Connect as a remote and press `key` ('' = only connect), held down for `hold` seconds.
    Returns the pass the TV hands out. The first time, the TV asks someone to press Allow."""
    import asyncio
    from tornado.httpclient import HTTPRequest
    from tornado.websocket import websocket_connect

    async def go() -> str:
        name = base64.b64encode(REMOTE.encode()).decode()
        url = (f"wss://{ip}:{REMOTE_PORT}/api/v2/channels/samsung.remote.control"
               f"?name={name}" + (f"&token={token}" if token else ""))
        # The TV signs its own certificate; this is a TV on the office Wi-Fi.
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        ws = await websocket_connect(HTTPRequest(url, ssl_options=ctx, connect_timeout=8))
        try:
            while True:
                raw = await asyncio.wait_for(ws.read_message(), wait)
                if raw is None:
                    raise OSError("the TV closed the remote connection")
                msg = json.loads(raw)
                if msg.get("event") == "ms.channel.connect":
                    break
                if msg.get("event") in ("ms.channel.unauthorized", "ms.channel.timeOut"):
                    raise OSError("nobody pressed Allow on the TV")
            for cmd in (("Press", "Release") if hold else ("Click",)) if key else ():
                await ws.write_message(json.dumps({"method": "ms.remote.control", "params": {
                    "Cmd": cmd, "DataOfCmd": key, "Option": "false",
                    "TypeOfRemote": "SendRemoteKey"}}))
                await asyncio.sleep(hold if cmd == "Press" else 1)
            return str((msg.get("data") or {}).get("token") or token)
        finally:
            ws.close()
    try:
        return asyncio.run(go())
    except asyncio.TimeoutError:
        raise OSError("nobody pressed Allow on the TV")
