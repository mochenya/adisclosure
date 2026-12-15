"""CNInfo 指纹 transport：原生 HTTPX2 契约、能力边界与组装。"""

from __future__ import annotations

import contextlib
import gzip
import json
import threading
import time
from collections.abc import Iterator, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import httpx2
import pytest

from adisclosure import CninfoClient
from adisclosure.cninfo.endpoints import BUILTIN_USER_AGENT, DEFAULT_IMPERSONATE
from adisclosure.cninfo.transport import CninfoCurlTransport, map_timeout_extension


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    hits: ClassVar[dict[str, int]] = {}
    seen_cookies: ClassVar[list[str]] = []

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _send(
        self,
        status: int,
        body: bytes,
        headers: Sequence[tuple[str, str]] = (),
    ) -> None:
        self.send_response(status)
        for key, value in headers:
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        with contextlib.suppress(BrokenPipeError):
            self.wfile.write(body)

    def _record(self) -> None:
        type(self).hits[self.path] = type(self).hits.get(self.path, 0) + 1
        type(self).seen_cookies.append(self.headers.get("Cookie") or "")

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self._record()
        payload = json.dumps(
            {
                "body": body.decode(),
                "content_type": self.headers.get("Content-Type"),
            }
        ).encode()
        self._send(200, payload, [("Content-Type", "application/json")])

    def do_GET(self) -> None:
        self._record()
        if self.path == "/json":
            self._send(
                200,
                json.dumps({"ok": True}).encode(),
                [("Content-Type", "application/json")],
            )
        elif self.path == "/gzip":
            raw = json.dumps({"gzip": True}).encode()
            self._send(
                200,
                gzip.compress(raw),
                [("Content-Type", "application/json"), ("Content-Encoding", "gzip")],
            )
        elif self.path == "/set-cookie":
            self._send(
                200,
                b"cookies",
                [
                    ("Content-Type", "text/plain"),
                    ("Set-Cookie", "a=1; Path=/"),
                    ("Set-Cookie", "b=2; Path=/"),
                ],
            )
        elif self.path == "/echo-cookie":
            self._send(
                200,
                (self.headers.get("Cookie") or "").encode(),
                [("Content-Type", "text/plain")],
            )
        elif self.path == "/echo-ua":
            self._send(
                200,
                (self.headers.get("User-Agent") or "").encode(),
                [("Content-Type", "text/plain")],
            )
        elif self.path == "/redirect":
            self._send(302, b"", [("Location", "/json")])
        elif self.path == "/big":
            chunk = b"x" * 8192
            total = chunk * 16
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(total)))
            self.end_headers()
            for _ in range(16):
                self.wfile.write(chunk)
                self.wfile.flush()
        elif self.path == "/stall":
            time.sleep(2.0)
            self._send(200, b"stall", [("Content-Type", "text/plain")])
        else:
            self._send(404, b"not found", [("Content-Type", "text/plain")])


@pytest.fixture
def local_server() -> Iterator[str]:
    _Handler.hits.clear()
    _Handler.seen_cookies.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


@pytest.fixture
def fingerprint_transport() -> Iterator[CninfoCurlTransport]:
    transport = CninfoCurlTransport(impersonate="firefox")
    try:
        yield transport
    finally:
        transport.close()


def test_default_client_uses_fingerprint_transport() -> None:
    client = CninfoClient()
    try:
        transport = client._session.client._transport
        assert isinstance(transport, CninfoCurlTransport)
        assert client.user_agent is None
        assert transport.impersonate == DEFAULT_IMPERSONATE
        assert transport._session.impersonate == DEFAULT_IMPERSONATE
        assert transport._session.discard_cookies is True
        assert transport._session.allow_redirects is False
        assert transport._session.default_headers is True
        assert transport._session.trust_env is False
        # 指纹档负责身份头，HTTPX2 默认 UA 已被移除。
        assert client._session.client.headers.get("User-Agent") is None
    finally:
        client.close()


def test_plain_mode_uses_native_transport_and_default_user_agent() -> None:
    client = CninfoClient(impersonate=None)
    try:
        transport = client._session.client._transport
        assert isinstance(transport, httpx2.HTTPTransport)
        assert not isinstance(transport, CninfoCurlTransport)
        assert client.user_agent == BUILTIN_USER_AGENT
        assert client._session.client.headers["User-Agent"] == BUILTIN_USER_AGENT
    finally:
        client.close()


def test_plain_mode_accepts_ssl_context() -> None:
    import ssl

    client = CninfoClient(impersonate=None, verify=ssl.create_default_context())
    try:
        assert not isinstance(client._session.client._transport, CninfoCurlTransport)
    finally:
        client.close()


def test_fingerprint_transport_accepts_ca_path(tmp_path: Path) -> None:
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text("dummy")
    transport = CninfoCurlTransport(impersonate="firefox", verify=ca_file)
    try:
        assert transport.verify == str(ca_file)
    finally:
        transport.close()


def test_fingerprint_client_wires_ca_path_to_transport(tmp_path: Path) -> None:
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text("dummy")
    client = CninfoClient(verify=ca_file)
    try:
        transport = client._session.client._transport
        assert isinstance(transport, CninfoCurlTransport)
        assert transport.verify == str(ca_file)
    finally:
        client.close()


def test_fingerprint_transport_rejects_ssl_context() -> None:
    import ssl

    with pytest.raises(ValueError):
        CninfoCurlTransport(impersonate="firefox", verify=ssl.create_default_context())


def test_explicit_user_agent_overrides_fingerprint(local_server: str) -> None:
    client = CninfoClient(user_agent="CustomUA/1.0")
    try:
        assert client.user_agent == "CustomUA/1.0"
        assert client._session.client.headers["User-Agent"] == "CustomUA/1.0"
        response = client._session.client.get(f"{local_server}/echo-ua")
        assert response.text == "CustomUA/1.0"
    finally:
        client.close()


def test_default_fingerprint_supplies_browser_user_agent(local_server: str) -> None:
    client = CninfoClient()
    try:
        response = client._session.client.get(f"{local_server}/echo-ua")
        assert response.text.startswith("Mozilla/5.0")
        assert "python-httpx2" not in response.text
    finally:
        client.close()


def test_native_request_response_and_post_body(
    local_server: str, fingerprint_transport: CninfoCurlTransport
) -> None:
    with httpx2.Client(transport=fingerprint_transport) as client:
        response = client.get(f"{local_server}/json")
        assert isinstance(response, httpx2.Response)
        assert response.status_code == 200
        assert response.json() == {"ok": True}

        echo = client.post(f"{local_server}/echo-body", json={"n": 1})
        assert echo.json() == {
            "body": '{"n":1}',
            "content_type": "application/json",
        }


def test_gzip_decoded_once_by_httpx2(
    local_server: str, fingerprint_transport: CninfoCurlTransport
) -> None:
    raw = json.dumps({"gzip": True}).encode()
    with httpx2.Client(transport=fingerprint_transport) as client:
        response = client.get(f"{local_server}/gzip")
        assert response.content == raw
        assert response.headers["Content-Encoding"] == "gzip"


def test_httpx2_stays_cookie_authority(
    local_server: str, fingerprint_transport: CninfoCurlTransport
) -> None:
    with httpx2.Client(transport=fingerprint_transport) as client:
        client.get(f"{local_server}/set-cookie")
        assert dict(client.cookies) == {"a": "1", "b": "2"}
        echo = client.get(f"{local_server}/echo-cookie")
        assert "a=1" in echo.text
        assert "b=2" in echo.text


def test_redirects_are_followed_by_httpx2_only_once(
    local_server: str, fingerprint_transport: CninfoCurlTransport
) -> None:
    with httpx2.Client(
        transport=fingerprint_transport, follow_redirects=True
    ) as client:
        response = client.get(f"{local_server}/redirect")
        assert response.status_code == 200
        assert [item.status_code for item in response.history] == [302]
        assert _Handler.hits["/json"] == 1


def test_stream_early_close_keeps_session_usable(
    local_server: str, fingerprint_transport: CninfoCurlTransport
) -> None:
    with httpx2.Client(transport=fingerprint_transport) as client:
        response = client.get(f"{local_server}/big")
        iterator = response.iter_bytes()
        first = next(iterator)
        assert first
        response.close()
        assert client.get(f"{local_server}/json").status_code == 200


def test_numeric_timeout_aborts_stalled_transfer(
    local_server: str, fingerprint_transport: CninfoCurlTransport
) -> None:
    with httpx2.Client(transport=fingerprint_transport, timeout=0.5) as client:
        started = time.monotonic()
        with pytest.raises(httpx2.TimeoutException):
            client.get(f"{local_server}/stall")
        assert time.monotonic() - started < 3.0


def test_timeout_none_disables_limit(
    local_server: str, fingerprint_transport: CninfoCurlTransport
) -> None:
    with httpx2.Client(transport=fingerprint_transport, timeout=None) as client:
        assert client.get(f"{local_server}/json").status_code == 200


def test_connection_error_maps_to_httpx2_connect_error(
    fingerprint_transport: CninfoCurlTransport,
) -> None:
    with (
        httpx2.Client(transport=fingerprint_transport, timeout=2.0) as client,
        pytest.raises(httpx2.ConnectError) as excinfo,
    ):
        client.get("http://127.0.0.1:1/")
    assert excinfo.value.__cause__ is not None


def test_transport_close_is_idempotent_and_rejects_requests(
    local_server: str,
) -> None:
    transport = CninfoCurlTransport(impersonate="firefox")
    with httpx2.Client(transport=transport, timeout=2.0) as client:
        assert client.get(f"{local_server}/json").status_code == 200
    transport.close()
    transport.close()
    with (
        httpx2.Client(transport=transport, timeout=2.0) as client,
        pytest.raises(httpx2.TransportError),
    ):
        client.get(f"{local_server}/json")


def test_map_timeout_extension_accepts_uniform_values() -> None:
    extension = {"connect": 5.0, "read": 5.0, "write": 5.0, "pool": 5.0}
    assert map_timeout_extension(extension) == 5.0
    disabled = {"connect": None, "read": None, "write": None, "pool": None}
    assert map_timeout_extension(disabled) is None
    assert map_timeout_extension(None) is None


def test_map_timeout_extension_rejects_unsupported_values() -> None:
    split = {"connect": 1.0, "read": 2.0, "write": 2.0, "pool": 2.0}
    with pytest.raises(ValueError):
        map_timeout_extension(split)
    negative = {"connect": -1.0, "read": -1.0, "write": -1.0, "pool": -1.0}
    with pytest.raises(ValueError):
        map_timeout_extension(negative)
    boolean = {"connect": True, "read": True, "write": True, "pool": True}
    with pytest.raises(TypeError):
        map_timeout_extension(boolean)
