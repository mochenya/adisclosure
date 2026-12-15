"""close 幂等、关闭状态与自定义 transport 生命周期。"""

from __future__ import annotations

import httpx2
import pytest

from adisclosure import ClientClosedError, RateLimitError, SseClient
from adisclosure.models import AnnouncementSource


class _FakeTransport(httpx2.BaseTransport):
    def __init__(self) -> None:
        self.closed = False
        self.requests = 0

    def handle_request(self, request: httpx2.Request) -> httpx2.Response:
        self.requests += 1
        return httpx2.Response(200, json={"ok": True})

    def close(self) -> None:
        self.closed = True


def test_close_is_idempotent() -> None:
    client = SseClient()
    client.close()
    client.close()
    assert client._session.is_closed


def test_context_manager_closes() -> None:
    with SseClient() as client:
        assert not client._session.is_closed
    assert client._session.is_closed


def test_closed_client_rejects_reentry_and_operations() -> None:
    client = SseClient()
    client.close()
    with pytest.raises(ClientClosedError) as excinfo, client:
        pass
    assert excinfo.value.source == AnnouncementSource.SSE
    with pytest.raises(ClientClosedError):
        client._session.ensure_open()


def test_custom_transport_is_closed_by_client() -> None:
    transport = _FakeTransport()
    client = SseClient(transport=transport)
    client.close()
    assert transport.closed


def test_session_retry_uses_injected_sleeper() -> None:
    client = SseClient(retries=1)
    sleeps: list[float] = []
    client._session.sleeper = sleeps.append
    attempts = {"count": 0}

    def operation() -> str:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RateLimitError(
                "limit", source=AnnouncementSource.SSE, retry_after=3.0
            )
        return "ok"

    try:
        assert client._session.retry(operation, retries=1) == "ok"
        assert attempts["count"] == 2
        assert sleeps == [3.0]
    finally:
        client.close()
