"""构造参数、操作覆盖与环境隔离。"""

from __future__ import annotations

from pathlib import Path

import httpx2
import pytest

from adisclosure import CninfoClient, SseClient, SzseClient
from adisclosure._internal.session import (
    resolve_operation_retries,
    resolve_operation_timeout,
)
from adisclosure._options import UNSET
from adisclosure.sse.endpoints import BUILTIN_USER_AGENT as SSE_USER_AGENT
from adisclosure.szse.endpoints import BUILTIN_USER_AGENT as SZSE_USER_AGENT


def _mock_transport() -> httpx2.MockTransport:
    def handler(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"ok": True})

    return httpx2.MockTransport(handler)


def test_client_defaults() -> None:
    cninfo = CninfoClient()
    sse = SseClient()
    szse = SzseClient()
    try:
        for client in (cninfo, sse, szse):
            assert client.timeout == 10.0
            assert client.retries == 2
            assert client.inter_page_delay == 0.2
        assert cninfo.user_agent is None
        assert sse.user_agent == SSE_USER_AGENT
        assert szse.user_agent == SZSE_USER_AGENT
    finally:
        cninfo.close()
        sse.close()
        szse.close()


def test_instances_are_isolated() -> None:
    first = SseClient(retries=1, timeout=5.0, inter_page_delay=0.0)
    second = SseClient()
    try:
        assert first.retries == 1
        assert second.retries == 2
        assert first.timeout == 5.0
        assert second.timeout == 10.0
        assert first.inter_page_delay == 0.0
        assert second.inter_page_delay == 0.2
    finally:
        first.close()
        second.close()


@pytest.mark.parametrize(
    ("kwargs", "exception"),
    [
        ({"timeout": -1.0}, ValueError),
        ({"timeout": float("nan")}, ValueError),
        ({"timeout": True}, TypeError),
        ({"retries": -1}, ValueError),
        ({"retries": 1.5}, TypeError),
        ({"retries": True}, TypeError),
        ({"inter_page_delay": -0.1}, ValueError),
        ({"inter_page_delay": float("inf")}, ValueError),
        ({"user_agent": "   "}, ValueError),
    ],
)
def test_invalid_common_options_are_rejected(
    kwargs: dict[str, object], exception: type[Exception]
) -> None:
    with pytest.raises(exception):
        SseClient(**kwargs)  # ty: ignore[invalid-argument-type]


def test_custom_transport_rejects_explicit_verify_proxy_limits() -> None:
    with pytest.raises(ValueError):
        SseClient(transport=_mock_transport(), verify=False)
    with pytest.raises(ValueError):
        SseClient(transport=_mock_transport(), proxy="http://127.0.0.1:9999")
    with pytest.raises(ValueError):
        SseClient(transport=_mock_transport(), limits=httpx2.Limits(max_connections=1))
    with pytest.raises(ValueError):
        CninfoClient(transport=_mock_transport(), impersonate=None)


def test_custom_transport_alone_is_accepted() -> None:
    client = CninfoClient(transport=_mock_transport())
    try:
        assert client.user_agent
    finally:
        client.close()


def test_fingerprint_rejects_limits_and_sslcontext() -> None:
    with pytest.raises(ValueError):
        CninfoClient(limits=httpx2.Limits(max_connections=1))
    import ssl

    with pytest.raises(ValueError):
        CninfoClient(verify=ssl.create_default_context())


def test_operation_overrides() -> None:
    assert resolve_operation_timeout(UNSET, instance=10.0) == 10.0
    assert resolve_operation_timeout(None, instance=10.0) is None
    assert resolve_operation_timeout(2.5, instance=10.0) == 2.5
    assert resolve_operation_timeout(httpx2.Timeout(3.0), instance=10.0) is not None

    assert resolve_operation_retries(None, instance=2) == 2
    assert resolve_operation_retries(0, instance=2) == 0
    with pytest.raises(ValueError):
        resolve_operation_retries(-1, instance=2)
    with pytest.raises(ValueError):
        resolve_operation_timeout(-0.5, instance=10.0)


def test_environment_variables_do_not_change_configuration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".env").write_text("SSE_TIMEOUT=1\nSSE_RETRIES=9\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SSE_TIMEOUT", "1")
    monkeypatch.setenv("SSE_RETRIES", "9")
    monkeypatch.setenv("CNINFO_TIMEOUT", "1")
    client = SseClient()
    try:
        assert client.timeout == 10.0
        assert client.retries == 2
    finally:
        client.close()
