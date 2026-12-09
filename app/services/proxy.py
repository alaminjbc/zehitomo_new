"""Optional HTTP proxy for Chrome.

A normal run connects directly. scripts/with_proxy.sh sets PROXY_URL for one
command, for example:

  http://user:password@host:8000

Chrome will not send proxy username and password from --proxy-server, so this
opens a local forwarder that adds the authentication.
"""

from __future__ import annotations

import base64
import os
import select
import socket
import threading
from dataclasses import dataclass
from urllib.parse import urlparse

from dotenv import load_dotenv

from app.config import ROOT

load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class UpstreamProxy:
    host: str
    port: int
    username: str
    password: str

    @property
    def label(self) -> str:
        return f"{self.host}:{self.port}"


def upstream_proxy() -> UpstreamProxy | None:
    raw = (os.environ.get("PROXY_URL") or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "http://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or not parsed.port:
        raise ValueError(
            "PROXY_URL must look like http://user:password@host:8000"
        )
    if parsed.username is None or parsed.password is None:
        raise ValueError("PROXY_URL is missing a username or password")
    return UpstreamProxy(
        host=parsed.hostname,
        port=parsed.port,
        username=parsed.username,
        password=parsed.password,
    )


class LocalProxy:
    """Local proxy Chrome can use without its own username and password."""

    def __init__(self, upstream: UpstreamProxy) -> None:
        self.upstream = upstream
        self._closed = False
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(32)
        self._sock.settimeout(0.5)
        self.port = self._sock.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, name="local-proxy", daemon=True)
        self._thread.start()

    @property
    def chrome_args(self) -> list[str]:
        return [
            f"--proxy-server=http://127.0.0.1:{self.port}",
            "--proxy-bypass-list=localhost,127.0.0.1",
        ]

    def close(self) -> None:
        self._closed = True
        try:
            self._sock.close()
        except OSError:
            pass

    def _serve(self) -> None:
        while not self._closed:
            try:
                client, _addr = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(
                target=self._handle,
                args=(client,),
                daemon=True,
            ).start()

    def _handle(self, client: socket.socket) -> None:
        upstream: socket.socket | None = None
        try:
            client.settimeout(60)
            data = _read_headers(client)
            if data is None:
                return
            head, rest = data.split(b"\r\n\r\n", 1)
            request_line = head.split(b"\r\n", 1)[0].decode("iso-8859-1", "replace")
            parts = request_line.split(" ")
            if len(parts) < 2:
                return
            method, target = parts[0].upper(), parts[1]
            upstream = socket.create_connection(
                (self.upstream.host, self.upstream.port),
                timeout=60,
            )
            token = base64.b64encode(
                f"{self.upstream.username}:{self.upstream.password}".encode()
            ).decode("ascii")
            if method == "CONNECT":
                upstream.sendall(
                    (
                        f"CONNECT {target} HTTP/1.1\r\n"
                        f"Host: {target}\r\n"
                        f"Proxy-Authorization: Basic {token}\r\n"
                        f"Proxy-Connection: keep-alive\r\n\r\n"
                    ).encode()
                )
                reply = _read_headers(upstream)
                if reply is None or b" 200 " not in reply.split(b"\r\n", 1)[0]:
                    client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
                    return
                client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                extra = reply.split(b"\r\n\r\n", 1)[1]
                if extra:
                    client.sendall(extra)
                if rest:
                    upstream.sendall(rest)
                _relay(client, upstream)
                return

            # Plain HTTP: forward the original request with auth added.
            lines = head.split(b"\r\n")
            forwarded = [lines[0]]
            forwarded.append(f"Proxy-Authorization: Basic {token}".encode())
            forwarded.extend(
                line
                for line in lines[1:]
                if not line.lower().startswith(b"proxy-authorization:")
            )
            upstream.sendall(b"\r\n".join(forwarded) + b"\r\n\r\n" + rest)
            _relay(client, upstream)
        except OSError:
            return
        finally:
            for sock in (client, upstream):
                if sock is None:
                    continue
                try:
                    sock.close()
                except OSError:
                    pass


def start_local_proxy() -> LocalProxy | None:
    upstream = upstream_proxy()
    if upstream is None:
        print("Proxy    : direct (PROXY_URL is empty)")
        return None
    local = LocalProxy(upstream)
    print(
        f"Proxy    : {upstream.username[:4]}… {upstream.label} via 127.0.0.1:{local.port}"
    )
    return local


def _read_headers(sock: socket.socket) -> bytes | None:
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            return None
        data += chunk
        if len(data) > 1024 * 1024:
            return None
    return data


def _relay(left: socket.socket, right: socket.socket) -> None:
    left.setblocking(False)
    right.setblocking(False)
    sockets = [left, right]
    while sockets:
        readable, _, _ = select.select(sockets, [], [], 120)
        if not readable:
            return
        for sock in readable:
            try:
                chunk = sock.recv(65536)
            except OSError:
                return
            if not chunk:
                return
            other = right if sock is left else left
            try:
                other.sendall(chunk)
            except OSError:
                return
