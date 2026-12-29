"""Hands the lobby videos to the lobby TV, and to nothing else on the Wi-Fi."""
from __future__ import annotations

import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional

from automations.lobby_tv.tv import FLAGS

PORT = 8791


def start(video: Callable[[int], Optional[Path]], allowed: Callable[[], str],
          port: int = PORT) -> ThreadingHTTPServer:
    """`video(n)` is the file for play number n; `allowed()` is the TV's address."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 120

        def log_message(self, *a):  # quiet: a TV asks for hundreds of pieces a video
            pass

        def do_HEAD(self):
            self._send(body=False)

        def do_GET(self):
            self._send(body=True)

        def _refuse(self, code: int) -> None:
            self.send_response(code)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _send(self, body: bool) -> None:
            if self.client_address[0] != allowed():
                return self._refuse(403)
            hit = re.fullmatch(r"/play/(\d+)\.mp4", self.path)
            path = video(int(hit.group(1))) if hit else None
            if path is None or not path.is_file():
                return self._refuse(404)
            size = path.stat().st_size
            lo, hi = 0, size - 1
            rng = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "").strip())
            part = bool(rng and (rng.group(1) or rng.group(2)))
            if part:
                if rng.group(1):
                    lo = int(rng.group(1))
                    hi = min(hi, int(rng.group(2))) if rng.group(2) else hi
                else:
                    lo = max(0, size - int(rng.group(2)))
                if lo > hi:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
            self.send_response(206 if part else 200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(hi - lo + 1))
            self.send_header("Accept-Ranges", "bytes")
            if part:
                self.send_header("Content-Range", f"bytes {lo}-{hi}/{size}")
            self.send_header("transferMode.dlna.org", "Streaming")
            self.send_header("contentFeatures.dlna.org", FLAGS)
            self.end_headers()
            if not body:
                return
            left = hi - lo + 1
            try:
                with path.open("rb") as f:
                    f.seek(lo)
                    while left > 0:
                        chunk = f.read(min(262144, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except OSError:
                self.close_connection = True   # the TV skipped ahead or stopped

    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
